from datetime import date, timedelta
import hashlib
import random


def _seed_from_product(product_name):
    digest = hashlib.sha256((product_name or 'product').encode('utf-8')).hexdigest()
    return int(digest[:16], 16)


def generate_price_trend(product_name, base_price, history_days=30, prediction_days=5):
    base_price = float(base_price or 0)
    rng = random.Random(_seed_from_product(product_name))

    history_dates = [
        (date.today() - timedelta(days=history_days - 1 - index)).isoformat()
        for index in range(history_days)
    ]

    history_prices = []
    current_price = base_price + rng.uniform(-120, 120)
    for _ in range(history_days):
        step = rng.uniform(-55, 55)
        mean_reversion = (base_price - current_price) * 0.12
        current_price += step + mean_reversion
        current_price = max(base_price * 0.78, min(base_price * 1.22, current_price))
        history_prices.append(round(current_price, 2))

    future_dates = [(date.today() + timedelta(days=index + 1)).isoformat() for index in range(prediction_days)]
    future_prices = []

    future_price = history_prices[-1]
    future_drift = rng.uniform(-28, 28)
    for _ in range(prediction_days):
        smooth_step = future_drift + rng.uniform(-18, 18)
        mean_reversion = (base_price - future_price) * 0.10
        future_price += smooth_step + mean_reversion
        future_price = max(base_price * 0.8, min(base_price * 1.2, future_price))
        future_prices.append(round(future_price, 2))
        future_drift *= 0.78

    combined_dates = history_dates + future_dates
    history_series = history_prices + [None] * prediction_days
    prediction_series = [None] * (history_days - 1) + [history_prices[-1]] + future_prices

    lowest_future_price = min(future_prices)
    lowest_future_index = future_prices.index(lowest_future_price)
    lowest_future_date = future_dates[lowest_future_index]

    buy_advice = (
        'Best time to buy: Next 5 days (predicted drop)'
        if lowest_future_price < history_prices[-1]
        else 'Prices may increase, consider buying now'
    )

    return {
        'history_dates': history_dates,
        'history_prices': history_prices,
        'future_dates': future_dates,
        'future_prices': future_prices,
        'labels': combined_dates,
        'history_series': history_series,
        'prediction_series': prediction_series,
        'lowest_future_price': lowest_future_price,
        'lowest_future_date': lowest_future_date,
        'buy_advice': buy_advice,
    }


def evaluate_price_alert(trend_data, target_price):
    target_price = float(target_price)
    future_prices = trend_data['future_prices']
    future_dates = trend_data['future_dates']

    qualifying = [
        (future_dates[index], price, index + 1)
        for index, price in enumerate(future_prices)
        if price <= target_price
    ]

    if qualifying:
        lowest_day, lowest_price, days_until = min(qualifying, key=lambda item: item[1])
        return {
            'triggered': True,
            'message': f'Price Drop Alert! Expected in next {days_until} days.',
            'detail': f'Predicted price may touch Rs. {lowest_price:.2f} on {lowest_day}.',
            'lowest_day': lowest_day,
            'lowest_price': lowest_price,
            'days_until': days_until,
        }

    lowest_price = trend_data['lowest_future_price']
    lowest_day = trend_data['lowest_future_date']
    return {
        'triggered': False,
        'message': 'No price drop expected soon.',
        'detail': f'Lowest predicted price is Rs. {lowest_price:.2f} on {lowest_day}.',
        'lowest_day': lowest_day,
        'lowest_price': lowest_price,
        'days_until': None,
    }
