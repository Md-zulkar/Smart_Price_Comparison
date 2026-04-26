import re

import pandas as pd

from data_loader import normalize_product_name


USE_CASES = {
    "gaming": {
        "keywords": {"gaming", "gamer", "bgmi", "pubg", "cod", "performance"},
        "tag": "Best for Gaming",
    },
    "camera": {
        "keywords": {"camera", "photo", "photography", "selfie", "portrait"},
        "tag": "Best for Camera",
    },
    "battery": {
        "keywords": {"battery", "backup", "charging", "long", "lasting"},
        "tag": "Best Battery Choice",
    },
    "budget": {
        "keywords": {"budget", "cheap", "value", "affordable"},
        "tag": "Best Budget Choice",
    },
}

FILLER_WORDS = {
    "best",
    "phone",
    "phones",
    "mobile",
    "mobiles",
    "smartphone",
    "smartphones",
    "under",
    "below",
    "between",
    "around",
    "near",
    "within",
    "good",
    "top",
    "show",
    "suggest",
    "recommend",
}


def parse_user_intent(query):
    raw_query = str(query or "").strip().lower()
    normalized_query = normalize_product_name(raw_query)
    max_budget = extract_max_budget(raw_query)
    use_case = infer_use_case(normalized_query)
    search_query = extract_search_keywords(normalized_query)

    return {
        "raw_query": raw_query,
        "normalized_query": normalized_query,
        "max_budget": max_budget,
        "use_case": use_case,
        "search_query": search_query,
    }


def extract_max_budget(query):
    compact = query.replace(",", "")
    budget_keywords = {"under", "below", "less than", "within", "budget", "around", "rs", "rupees"}
    numeric_values = [float(value) for value in re.findall(r"\d{4,6}", compact)]

    if numeric_values and any(keyword in compact for keyword in budget_keywords):
        return max(numeric_values)

    patterns = [
        r"(?:under|below|less than|within)\s*(\d{4,6})",
        r"budget\s*(\d{4,6})",
        r"around\s*(\d{4,6})",
        r"(\d{4,6})\s*(?:budget|rs|rupees)",
    ]

    for pattern in patterns:
        match = re.search(pattern, compact)
        if match:
            return float(match.group(1))
    return None


def infer_use_case(normalized_query):
    tokens = set(normalized_query.split())
    for use_case, config in USE_CASES.items():
        if tokens & config["keywords"]:
            return use_case
    return "overall"


def extract_search_keywords(normalized_query):
    tokens = []
    for token in normalized_query.split():
        if token.isdigit():
            continue
        if token in FILLER_WORDS:
            continue
        if any(token in config["keywords"] for config in USE_CASES.values()):
            continue
        tokens.append(token)
    return " ".join(tokens)


def recommend_products(df, query, limit=3):
    intent = parse_user_intent(query)
    candidates = df.copy()

    if intent["max_budget"] is not None:
        budget_filtered = candidates[candidates["Best_Price"].fillna(float("inf")) <= intent["max_budget"]]
        if not budget_filtered.empty:
            candidates = budget_filtered

    if candidates.empty:
        return []

    ranked = score_products(candidates, intent)
    top = ranked.head(limit).copy()

    if top.empty:
        return []

    top["Advisor_Tag"] = build_tags(top, intent)
    top["Advisor_Reason"] = top.apply(lambda row: build_reason(row, intent), axis=1)

    return top[
        [
            "Product",
            "Best_Price",
            "Best_Platform",
            "Best_Rating",
            "Advisor_Tag",
            "Advisor_Reason",
        ]
    ].rename(
        columns={
            "Best_Price": "Price",
            "Best_Platform": "Platform",
            "Best_Rating": "Rating",
        }
    ).to_dict(orient="records")


def should_limit_results(query):
    intent = parse_user_intent(query)
    return intent["use_case"] in {"gaming", "camera", "battery"} and intent["max_budget"] is not None


def select_intent_products(df, query, limit=3):
    intent = parse_user_intent(query)
    candidates = df.copy()

    if intent["max_budget"] is not None:
        budget_filtered = candidates[candidates["Best_Price"].fillna(float("inf")) <= intent["max_budget"]]
        if not budget_filtered.empty:
            candidates = budget_filtered

    if candidates.empty:
        return candidates.head(0)

    ranked = score_products(candidates, intent)
    return ranked.head(limit).copy()


def score_products(df, intent):
    ranked = df.copy()

    price_min = ranked["Best_Price"].min()
    price_max = ranked["Best_Price"].max()
    price_span = max(price_max - price_min, 1)

    ranked["Price_Norm"] = ranked["Best_Price"].apply(
        lambda price: 0 if pd.isna(price) else (price - price_min) / price_span
    )
    ranked["Rating_Norm"] = ranked["Best_Rating"].fillna(0) / 5
    ranked["Availability_Norm"] = ranked["Available_Count"].fillna(0) / 3

    ranked["Value_Score"] = (
        ranked["Rating_Norm"] * 42
        + (1 - ranked["Price_Norm"]) * 28
        + ranked["Availability_Norm"] * 10
    )

    ranked["Use_Case_Score"] = ranked.apply(
        lambda row: compute_use_case_score(row, intent["use_case"], intent["max_budget"]),
        axis=1,
    )

    ranked["Advisor_Score"] = ranked["Value_Score"] + ranked["Use_Case_Score"]
    return ranked.sort_values(
        ["Advisor_Score", "Available_Count", "Best_Rating", "Best_Price"],
        ascending=[False, False, False, True],
    )


def compute_use_case_score(row, use_case, max_budget):
    rating = row["Rating_Norm"]
    price_norm = row["Price_Norm"]
    availability = row["Availability_Norm"]

    if use_case == "gaming":
        return rating * 18 + price_norm * 10 + availability * 4
    if use_case == "camera":
        return rating * 22 + price_norm * 6 + availability * 4
    if use_case == "battery":
        return rating * 18 + (1 - abs(price_norm - 0.45)) * 8 + availability * 4
    if use_case == "budget":
        budget_boost = 0
        if max_budget:
            budget_boost = max(0, 1 - (row["Best_Price"] / max_budget)) * 12
        return rating * 14 + (1 - price_norm) * 12 + budget_boost + availability * 4
    return rating * 18 + (1 - price_norm) * 8 + availability * 6


def build_tags(top, intent):
    tags = []
    used = set()

    primary_tag = USE_CASES.get(intent["use_case"], {}).get("tag", "Best Overall")

    for index, (_, row) in enumerate(top.iterrows()):
        if index == 0:
            tag = primary_tag
        elif row["Best_Price"] == top["Best_Price"].min():
            tag = "Best Budget Choice"
        elif row["Best_Rating"] == top["Best_Rating"].max():
            tag = "Best Rated"
        else:
            tag = "Best Overall"

        if tag in used:
            fallback_tags = ["Best Overall", "Best Value", "Top Pick"]
            tag = next((item for item in fallback_tags if item not in used), "Top Pick")

        used.add(tag)
        tags.append(tag)

    return tags


def build_reason(row, intent):
    price_text = f"Rs. {row['Best_Price']:.2f}" if pd.notna(row["Best_Price"]) else "current price unavailable"
    rating_text = f"{row['Best_Rating']:.1f}" if pd.notna(row["Best_Rating"]) else "no rating"
    platform_text = str(row.get("Best_Platform") or "available seller").title()
    availability = int(row.get("Available_Count", 0))

    parts = [
        f"It stands out with a {rating_text} rating and a best listed price of {price_text} on {platform_text}.",
    ]

    if intent["max_budget"] is not None and pd.notna(row["Best_Price"]) and row["Best_Price"] <= intent["max_budget"]:
        parts.append(f"It fits within the budget of Rs. {intent['max_budget']:.0f}.")

    if availability >= 2:
        parts.append("It also has stronger cross-platform availability, which makes the comparison more reliable.")

    if intent["use_case"] == "gaming":
        parts.append("For gaming queries, this option scores well because it balances stronger rating with a more capable price segment.")
    elif intent["use_case"] == "camera":
        parts.append("For camera-focused searches, the recommendation leans on its higher rating and stronger overall value.")
    elif intent["use_case"] == "battery":
        parts.append("For battery-focused searches, it offers a dependable value-to-rating balance in this range.")
    elif intent["use_case"] == "budget":
        parts.append("It is a smart budget pick because it keeps the price controlled without giving up too much rating.")
    else:
        parts.append("It is recommended as a balanced overall choice instead of simply the cheapest product.")

    return " ".join(parts)
