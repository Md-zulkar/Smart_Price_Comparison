import re
import pandas as pd

STOP_WORDS = {
    "and",
    "for",
    "the",
    "with",
    "dual",
    "smartphone",
    "phone",
    "mobile",
}

def normalize_product_name(name):
    text = str(name or "").strip().lower()
    text = re.sub(r"[^a-z0-9\s]", " ", text)
    tokens = [token for token in text.split() if token and token not in STOP_WORDS]
    return " ".join(tokens)


def build_match_key(name):
    normalized = normalize_product_name(name)
    tokens = sorted(dict.fromkeys(normalized.split()))
    return " ".join(tokens)


def prepare_platform_frame(path):
    df = pd.read_csv(path).copy()
    df["Product_Name"] = df["Product_Name"].fillna("").astype(str).str.strip()
    df["Price"] = pd.to_numeric(df["Price"], errors="coerce")
    df["Rating"] = pd.to_numeric(df["Rating"], errors="coerce")
    df["Normalized_Name"] = df["Product_Name"].apply(normalize_product_name)
    df["Match_Key"] = df["Product_Name"].apply(build_match_key)
    return df


def load_data():
    flipkart = prepare_platform_frame("data_source/flipkart_cleaned.csv")
    meesho = prepare_platform_frame("data_source/meesho_demo_data.csv")
    amazon = prepare_platform_frame("data_source/amazon_demo_data.csv")
    return flipkart, meesho, amazon
