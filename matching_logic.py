from data_loader import load_data


def summarize_platform(df, suffix):
    summarized = (
        df.sort_values(["Match_Key", "Price", "Rating"], ascending=[True, True, False])
        .groupby("Match_Key", as_index=False)
        .agg(
            Product=("Product_Name", "first"),
            Normalized_Name=("Normalized_Name", "first"),
            Price=("Price", "min"),
            Rating=("Rating", "max"),
        )
    )

    return summarized.rename(
        columns={
            "Product": f"Product_{suffix}",
            "Price": f"Price_{suffix}",
            "Rating": f"Rating_{suffix}",
        }
    )


def process_data():
    flipkart, meesho, amazon = load_data()

    flipkart_summary = summarize_platform(flipkart, "flipkart")
    meesho_summary = summarize_platform(meesho, "meesho")
    amazon_summary = summarize_platform(amazon, "amazon")

    df = flipkart_summary.merge(meesho_summary, on="Match_Key", how="outer", suffixes=("", "_meesho"))
    df = df.merge(amazon_summary, on="Match_Key", how="outer", suffixes=("", "_amazon"))

    df["Normalized_Name"] = (
        df["Normalized_Name"]
        .fillna(df.get("Normalized_Name_meesho"))
        .fillna(df.get("Normalized_Name_amazon"))
    )

    df["Product"] = (
        df["Product_flipkart"]
        .fillna(df.get("Product_meesho"))
        .fillna(df.get("Product_amazon"))
    )

    price_columns = ["Price_flipkart", "Price_meesho", "Price_amazon"]
    rating_columns = ["Rating_flipkart", "Rating_meesho", "Rating_amazon"]

    df["Available_Count"] = df[price_columns].notna().sum(axis=1)
    df["Best_Price"] = df[price_columns].min(axis=1, skipna=True)
    df["Best_Rating"] = df[rating_columns].max(axis=1, skipna=True)
    df["Best_Platform"] = df[price_columns].idxmin(axis=1, skipna=True).str.replace("Price_", "", regex=False)
    df["Search_Text"] = (df["Product"].fillna("") + " " + df["Normalized_Name"].fillna("")).str.strip()

    final_df = df[
        [
            "Product",
            "Price_flipkart",
            "Price_meesho",
            "Price_amazon",
            "Rating_flipkart",
            "Rating_meesho",
            "Rating_amazon",
            "Best_Price",
            "Best_Rating",
            "Best_Platform",
            "Available_Count",
            "Search_Text",
        ]
    ].sort_values(["Available_Count", "Best_Price"], ascending=[False, True], na_position="last")

    return final_df.reset_index(drop=True)
