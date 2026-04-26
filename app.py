import sqlite3
from functools import lru_cache, wraps
from pathlib import Path
from urllib.parse import parse_qs, quote, quote_plus, unquote, urlparse

import requests
from bs4 import BeautifulSoup
from flask import Flask, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from deal_advisor import recommend_products, select_intent_products, should_limit_results
from matching_logic import process_data
from price_trends import evaluate_price_alert, generate_price_trend

BASE_DIR = Path(__file__).resolve().parent
DATABASE_PATH = BASE_DIR / 'database.db'

app = Flask(__name__)
app.secret_key = 'smart-price-comparison-auth-dev'
app.config['DATABASE'] = str(DATABASE_PATH)

PLATFORM_SEARCH_URLS = {
    'flipkart': 'https://www.flipkart.com/search?q={query}',
    'meesho': 'https://www.meesho.com/search?q={query}',
    'amazon': 'https://www.amazon.in/s?k={query}&i=electronics',
}

SEARCH_PLATFORM_DOMAINS = {
    'flipkart': 'www.flipkart.com',
    'meesho': 'www.meesho.com',
    'amazon': 'www.amazon.in',
}

PLATFORM_FALLBACK_PRIORITY = {
    'flipkart': 0,
    'amazon': 1,
    'meesho': 2,
}

ACCESSORY_TERMS = {
    'cover',
    'covers',
    'case',
    'cases',
    'tempered',
    'glass',
    'protector',
    'flip',
    'wallet',
    'skin',
    'guard',
    'back',
    'bumper',
    'pouch',
    'stand',
    'holder',
    'charger',
    'cable',
}

SEARCH_HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/135.0 Safari/537.36'
}

IMAGE_VARIANTS = [
    {'background': ('#edf6ff', '#dbeafe'), 'device': '#18212f', 'accent': '#38bdf8', 'rotation': '-4 320 210', 'camera': True},
    {'background': ('#f6fbff', '#e2ecf8'), 'device': '#233246', 'accent': '#22c55e', 'rotation': '4 320 210', 'camera': True},
    {'background': ('#eff7ff', '#dce8f7'), 'device': '#111827', 'accent': '#60a5fa', 'rotation': '0 320 210', 'camera': True},
    {'background': ('#f8fbff', '#e6eef8'), 'device': '#27364a', 'accent': '#0ea5e9', 'rotation': '2 320 210', 'camera': True},
]


def get_db():
    db = g.get('db')
    if db is None:
        db = sqlite3.connect(app.config['DATABASE'], timeout=30, check_same_thread=False)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys = ON')
        g.db = db
    return db


@app.teardown_appcontext
def close_db(_error=None):
    db = g.pop('db', None)
    if db is not None:
        db.close()


def init_db():
    database_file = Path(app.config['DATABASE'])
    database_file.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(app.config['DATABASE'], timeout=30)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys = ON')
    cursor = db.cursor()
    cursor.execute(
        '''
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL
        )
        '''
    )
    cursor.execute(
        '''
        CREATE TABLE IF NOT EXISTS alerts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            product_name TEXT NOT NULL,
            target_price REAL NOT NULL,
            UNIQUE(user_id, product_name),
            FOREIGN KEY(user_id) REFERENCES users(id)
        )
        '''
    )
    cursor.execute(
        '''
        CREATE TABLE IF NOT EXISTS saved_products (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            product_name TEXT NOT NULL,
            platform TEXT NOT NULL,
            price REAL NOT NULL,
            UNIQUE(user_id, product_name, platform),
            FOREIGN KEY(user_id) REFERENCES users(id)
        )
        '''
    )
    db.commit()
    db.close()


def login_required(view_func):
    @wraps(view_func)
    def wrapped_view(*args, **kwargs):
        if not session.get('user_id'):
            flash('Please log in to access your dashboard.', 'warning')
            return redirect(url_for('login'))
        return view_func(*args, **kwargs)

    return wrapped_view


def build_product_svg(product_name, variant, index):
    background_start, background_end = variant['background']
    device = variant['device']
    accent = variant['accent']
    rotation = variant['rotation']
    camera_module = ''
    if variant['camera']:
        camera_module = f'''
        <rect x="362" y="88" width="66" height="66" rx="18" fill="#111827" opacity="0.18"/>
        <circle cx="386" cy="112" r="10" fill="{accent}"/>
        <circle cx="410" cy="112" r="10" fill="#ffffff"/>
        <circle cx="398" cy="136" r="10" fill="#93c5fd"/>
        '''

    svg = f'''
    <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 420">
      <defs>
        <linearGradient id="bg{index}" x1="0%" y1="0%" x2="100%" y2="100%">
          <stop offset="0%" stop-color="{background_start}"/>
          <stop offset="100%" stop-color="{background_end}"/>
        </linearGradient>
        <linearGradient id="screen{index}" x1="0%" y1="0%" x2="100%" y2="100%">
          <stop offset="0%" stop-color="#ffffff"/>
          <stop offset="100%" stop-color="#dbeafe"/>
        </linearGradient>
      </defs>

      <rect width="640" height="420" rx="34" fill="url(#bg{index})"/>
      <ellipse cx="320" cy="350" rx="194" ry="26" fill="#0f172a" opacity="0.08"/>
      <circle cx="102" cy="84" r="48" fill="#ffffff" opacity="0.32"/>
      <circle cx="546" cy="80" r="36" fill="{accent}" opacity="0.14"/>
      <rect x="42" y="44" width="150" height="14" rx="7" fill="#ffffff" opacity="0.72"/>
      <rect x="42" y="70" width="104" height="10" rx="5" fill="#ffffff" opacity="0.48"/>

      <g transform="rotate({rotation})">
        <rect x="208" y="56" width="224" height="320" rx="34" fill="{device}"/>
        <rect x="220" y="72" width="200" height="288" rx="26" fill="url(#screen{index})"/>
        <rect x="286" y="83" width="68" height="10" rx="5" fill="#111827" opacity="0.38"/>
        <rect x="246" y="126" width="148" height="92" rx="18" fill="#ffffff" opacity="0.85"/>
        <rect x="246" y="234" width="110" height="12" rx="6" fill="{accent}" opacity="0.85"/>
        <rect x="246" y="258" width="148" height="12" rx="6" fill="#94a3b8" opacity="0.70"/>
        <rect x="246" y="282" width="132" height="12" rx="6" fill="#94a3b8" opacity="0.50"/>
        <rect x="246" y="314" width="76" height="18" rx="9" fill="{accent}" opacity="0.95"/>
        {camera_module}
      </g>
    </svg>
    '''.strip()
    return f'data:image/svg+xml;utf8,{quote(svg)}'


def build_product_image_urls(product_name):
    return [build_product_svg(product_name, variant, index) for index, variant in enumerate(IMAGE_VARIANTS, start=1)]


def build_phone_search_query(product_name, platform=None):
    cleaned_name = str(product_name or '').strip()
    if not cleaned_name:
        return 'smartphone'

    normalized_name = ' '.join(cleaned_name.split())
    platform_key = (platform or '').lower()

    if platform_key == 'amazon':
        return ' '.join([f'"{normalized_name}"', 'smartphone', 'mobile phone', 'handset'])
    if platform_key == 'flipkart':
        return ' '.join([normalized_name, 'smartphone', 'mobile phone'])
    if platform_key == 'meesho':
        return ' '.join([normalized_name, 'phone', 'smartphone'])

    return ' '.join([normalized_name, 'smartphone', 'mobile phone'])


def extract_redirect_target(url):
    if not url:
        return None

    parsed = urlparse(url)
    if 'duckduckgo.com' in parsed.netloc and parsed.path.startswith('/l/'):
        target = parse_qs(parsed.query).get('uddg', [None])[0]
        return unquote(target) if target else None
    if url.startswith('//'):
        return f'https:{url}'
    return url


def build_platform_search_variants(platform, product_name):
    domain = SEARCH_PLATFORM_DOMAINS.get((platform or '').lower())
    normalized_name = ' '.join(str(product_name or '').split()).strip()
    if not domain or not normalized_name:
        return []

    return [
        f'site:{domain} "{normalized_name}" smartphone',
        f'site:{domain} "{normalized_name}" "mobile phone"',
        f'site:{domain} {normalized_name} phone',
    ]


def is_valid_product_url(platform, url):
    if not url:
        return False

    lowered = url.lower()
    domain = SEARCH_PLATFORM_DOMAINS.get((platform or '').lower(), '')
    if domain and domain not in lowered:
        return False
    if any(term in lowered for term in ACCESSORY_TERMS):
        return False
    return True


def is_actual_phone_result(platform, title, url, product_name):
    lowered_title = ' '.join(str(title or '').lower().split())
    lowered_url = str(url or '').lower()
    if not lowered_title and not lowered_url:
        return False

    if any(term in lowered_title or term in lowered_url for term in ACCESSORY_TERMS):
        return False

    normalized_name = normalize_search_text(product_name)
    tokens = [token for token in normalized_name.split() if token]
    if not tokens:
        return False

    title_token_hits = sum(token in lowered_title for token in tokens)
    url_token_hits = sum(token in lowered_url for token in tokens)
    required_hits = 2 if len(tokens) >= 2 else 1

    return is_valid_product_url(platform, url) and (title_token_hits >= required_hits or url_token_hits >= required_hits)


def normalize_search_text(text):
    cleaned = ''.join(char.lower() if char.isalnum() or char.isspace() else ' ' for char in str(text or ''))
    return ' '.join(cleaned.split())


@lru_cache(maxsize=256)
def resolve_actual_product_url(platform, product_name):
    platform_key = (platform or '').lower()
    search_queries = build_platform_search_variants(platform_key, product_name)

    for query in search_queries:
        try:
            response = requests.get(
                'https://html.duckduckgo.com/html/',
                params={'q': query},
                headers=SEARCH_HEADERS,
                timeout=12,
            )
            if response.status_code not in (200, 202):
                continue

            soup = BeautifulSoup(response.text, 'html.parser')
            for result_link in soup.select('a.result__a'):
                title = result_link.get_text(' ', strip=True)
                resolved_url = extract_redirect_target(result_link.get('href'))
                if is_actual_phone_result(platform_key, title, resolved_url, product_name):
                    return resolved_url
        except requests.RequestException:
            continue

    return None


def build_platform_link(platform, product_name):
    template = PLATFORM_SEARCH_URLS.get((platform or '').lower())
    if not template:
        return None
    return template.format(query=quote_plus(build_phone_search_query(product_name, platform)))


def build_fallback_search_link(platform, product_name):
    domain = SEARCH_PLATFORM_DOMAINS.get((platform or '').lower())
    if not domain:
        return build_platform_link(platform, product_name)

    search_terms = build_phone_search_query(product_name, platform).replace('"', '')
    site_query = f'site:{domain} {search_terms}'
    return f'https://www.google.com/search?q={quote_plus(site_query)}'


def build_buy_now_search_url(platform, product_name, price=None):
    domain = SEARCH_PLATFORM_DOMAINS.get((platform or '').lower())
    if not domain:
        return build_platform_link(platform, product_name)

    normalized_name = ' '.join(str(product_name or '').split()).strip() or 'smartphone'
    exclusion_terms = '-cover -case -flip -tempered -protector -back -wallet -skin -guard'
    keywords = f'site:{domain} "{normalized_name}" smartphone "mobile phone" buy price {exclusion_terms}'

    if price not in (None, ''):
        try:
            price_value = float(price)
            keywords += f' "{int(round(price_value))}"'
        except (TypeError, ValueError):
            pass

    return f'https://www.google.com/search?q={quote_plus(keywords)}'


def build_buy_now_link(platform, product_name, price=None):
    if not platform:
        return None

    params = [f'platform={quote_plus(str(platform))}', f'product={quote_plus(str(product_name or ""))}']
    if price not in (None, ''):
        params.append(f'price={quote_plus(str(price))}')
    return f'/buy-now?{"&".join(params)}'


def build_search_phone_link(platform, product_name):
    if not platform:
        return None
    return f'/search-phone?platform={quote_plus(str(platform))}&product={quote_plus(str(product_name or ""))}'


def get_current_user():
    user_id = session.get('user_id')
    if not user_id:
        return None
    return get_db().execute('SELECT * FROM users WHERE id = ?', (user_id,)).fetchone()


def fetch_saved_products(user_id):
    rows = get_db().execute(
        'SELECT id, product_name, platform, price FROM saved_products WHERE user_id = ? ORDER BY id DESC',
        (user_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def fetch_alerts(user_id):
    rows = get_db().execute(
        'SELECT id, product_name, target_price FROM alerts WHERE user_id = ? ORDER BY id DESC',
        (user_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def match_product_row(product_name, df):
    exact_match = df[df['Product'] == product_name]
    if not exact_match.empty:
        return exact_match.iloc[0].to_dict()

    contains_match = df[df['Product'].str.contains(product_name, case=False, na=False)]
    if not contains_match.empty:
        return contains_match.iloc[0].to_dict()
    return None


def enrich_products(products):
    enriched = []
    for product in products:
        item = dict(product)
        product_name = item.get('Product', '')
        best_platform = item.get('Best_Platform') or item.get('Platform')
        best_price = item.get('Best_Price')
        if best_price is None:
            best_price = item.get('Price')

        trend_data = generate_price_trend(product_name, best_price or 10000)
        item['Product_Images'] = build_product_image_urls(product_name)
        item['Best_Product_Link'] = build_buy_now_link(best_platform, product_name, best_price)
        item['Flipkart_Link'] = build_search_phone_link('flipkart', product_name)
        item['Meesho_Link'] = build_search_phone_link('meesho', product_name)
        item['Amazon_Link'] = build_search_phone_link('amazon', product_name)
        item['Trend_Chart'] = {
            'labels': trend_data['labels'],
            'history': trend_data['history_series'],
            'prediction': trend_data['prediction_series'],
            'lowestPredictionDate': trend_data['lowest_future_date'],
            'lowestPredictionPrice': trend_data['lowest_future_price'],
        }
        item['Buy_Advice'] = trend_data['buy_advice']
        item['Lowest_Prediction_Date'] = trend_data['lowest_future_date']
        item['Lowest_Prediction_Price'] = trend_data['lowest_future_price']
        item['Trend_Suggestion'] = (
            f"Predicted lowest price is Rs. {trend_data['lowest_future_price']:.2f} on {trend_data['lowest_future_date']}."
        )
        enriched.append(item)
    return enriched


def apply_search(df, query):
    ranked = df.copy()
    if not query:
        return ranked.sort_values(['Available_Count', 'Best_Price'], ascending=[False, True]).head(12)

    query_tokens = [token for token in query.lower().split() if token]
    ranked['Match_Score'] = ranked['Search_Text'].apply(
        lambda text: sum(token in str(text).lower() for token in query_tokens)
    )
    strong_matches = ranked[ranked['Match_Score'] > 0]
    if strong_matches.empty:
        return ranked.head(12)
    return strong_matches.sort_values(
        ['Available_Count', 'Match_Score', 'Best_Price'],
        ascending=[False, False, True],
    )


@lru_cache(maxsize=1)
def get_processed_data():
    return process_data()


def build_dashboard_context(query, user_id):
    df = get_processed_data()
    filtered = apply_search(df, query)
    if should_limit_results(query):
        display_frame = select_intent_products(filtered, query, limit=3)
    else:
        display_frame = filtered

    products = enrich_products(display_frame.to_dict(orient='records'))
    advisor_picks = enrich_products(recommend_products(filtered, query)) if not filtered.empty else []
    saved_products = fetch_saved_products(user_id)
    saved_keys = {(item['product_name'], item['platform']) for item in saved_products}

    for product in products:
        key = (product.get('Product'), product.get('Best_Platform'))
        product['Is_Saved'] = key in saved_keys

    alerts = []
    for alert in fetch_alerts(user_id):
        matched_product = match_product_row(alert['product_name'], df)
        if matched_product:
            trend_data = generate_price_trend(matched_product['Product'], matched_product['Best_Price'] or 10000)
            status = evaluate_price_alert(trend_data, alert['target_price'])
            alerts.append(
                {
                    'id': alert['id'],
                    'product_name': alert['product_name'],
                    'target_price': alert['target_price'],
                    'best_price': matched_product['Best_Price'],
                    'best_platform': matched_product['Best_Platform'],
                    'status': status,
                }
            )
        else:
            alerts.append(
                {
                    'id': alert['id'],
                    'product_name': alert['product_name'],
                    'target_price': alert['target_price'],
                    'best_price': None,
                    'best_platform': None,
                    'status': {
                        'triggered': False,
                        'message': 'No price trend available yet.',
                        'detail': 'Search this product again to refresh prediction.',
                    },
                }
            )

    return {
        'query': query,
        'products': products,
        'advisor_picks': advisor_picks,
        'saved_products': saved_products,
        'alerts': alerts,
    }


def build_cart_items(user_id):
    items = []
    for product in fetch_saved_products(user_id):
        items.append(
            {
                'key': str(product['id']),
                'product_name': product['product_name'],
                'best_platform': product['platform'],
                'best_price': product['price'],
                'product_image': build_product_image_urls(product['product_name'])[0],
                'product_link': build_buy_now_link(product['platform'], product['product_name'], product['price']),
                'quantity': 1,
            }
        )
    return items


def build_notification_items(user_id):
    df = get_processed_data()
    items = []
    for alert in fetch_alerts(user_id):
        matched_product = match_product_row(alert['product_name'], df)
        best_platform = matched_product['Best_Platform'] if matched_product else 'flipkart'
        best_price = matched_product['Best_Price'] if matched_product else alert['target_price']
        trend_data = generate_price_trend(alert['product_name'], best_price or 10000)
        status = evaluate_price_alert(trend_data, alert['target_price'])
        items.append(
            {
                'key': str(alert['id']),
                'product_name': alert['product_name'],
                'best_platform': best_platform,
                'best_price': best_price,
                'target_price': alert['target_price'],
                'product_link': build_buy_now_link(best_platform, alert['product_name'], best_price),
                'product_image': build_product_image_urls(alert['product_name'])[0],
                'status': status,
                'buy_advice': trend_data['buy_advice'],
                'lowest_prediction_date': trend_data['lowest_future_date'],
                'lowest_prediction_price': trend_data['lowest_future_price'],
            }
        )
    return items


def get_platform_candidates(product_name, preferred_platform=None, preferred_price=None):
    candidates = []
    df = get_processed_data()
    matched_product = match_product_row(product_name, df)

    if matched_product:
        for platform, price_key in (
            ('flipkart', 'Price_flipkart'),
            ('meesho', 'Price_meesho'),
            ('amazon', 'Price_amazon'),
        ):
            price = matched_product.get(price_key)
            if price == price:
                candidates.append((platform, float(price)))

    if preferred_platform and all(platform != preferred_platform for platform, _ in candidates):
        try:
            fallback_price = float(preferred_price)
        except (TypeError, ValueError):
            fallback_price = 10**12
        candidates.append((preferred_platform, fallback_price))

    candidates.sort(key=lambda item: item[1])
    return candidates


@app.context_processor
def inject_counts():
    user_id = session.get('user_id')
    if not user_id:
        return {'saved_count': 0, 'alert_count': 0, 'cart_count': 0, 'notification_count': 0}
    db = get_db()
    saved_count = db.execute('SELECT COUNT(*) FROM saved_products WHERE user_id = ?', (user_id,)).fetchone()[0]
    alert_count = db.execute('SELECT COUNT(*) FROM alerts WHERE user_id = ?', (user_id,)).fetchone()[0]
    return {
        'saved_count': saved_count,
        'alert_count': alert_count,
        'cart_count': saved_count,
        'notification_count': alert_count,
    }


@app.route('/start')
def index():
    if session.get('user_id'):
        return redirect(url_for('home'))
    return redirect(url_for('login'))


@app.route('/signup', methods=['GET', 'POST'])
def signup():
    if session.get('user_id'):
        return redirect(url_for('home'))

    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        email = request.form.get('email', '').strip().lower()
        password = request.form.get('password', '').strip()

        if not username or not email or not password:
            flash('Please fill all signup fields.', 'danger')
            return render_template('signup.html')

        db = get_db()
        existing_user = db.execute('SELECT id FROM users WHERE email = ?', (email,)).fetchone()
        if existing_user:
            flash('An account with this email already exists.', 'danger')
            return render_template('signup.html')

        db.execute(
            'INSERT INTO users (username, email, password_hash) VALUES (?, ?, ?)',
            (username, email, generate_password_hash(password)),
        )
        db.commit()
        flash('Signup successful. Please log in.', 'success')
        return redirect(url_for('login'))

    return render_template('signup.html')


@app.route('/login', methods=['GET', 'POST'])
def login():
    if session.get('user_id'):
        return redirect(url_for('home'))

    if request.method == 'POST':
        email = request.form.get('email', '').strip().lower()
        password = request.form.get('password', '').strip()
        user = get_db().execute('SELECT * FROM users WHERE email = ?', (email,)).fetchone()

        if user and check_password_hash(user['password_hash'], password):
            session.clear()
            session['user_id'] = user['id']
            session['username'] = user['username']
            flash('Welcome back.', 'success')
            return redirect(url_for('home'))

        flash('Invalid email or password.', 'danger')

    return render_template('login.html')


@app.route('/logout')
def logout():
    session.clear()
    flash('You have been logged out.', 'info')
    return redirect(url_for('login'))


@app.route('/dashboard')
@login_required
def dashboard():
    return redirect(url_for('home'))


@app.route('/home', methods=['GET', 'POST'])
@app.route('/', methods=['GET', 'POST'])
@login_required
def home():
    if request.method == 'POST':
        query = request.form.get('product', '').strip().lower()
        return redirect(url_for('results', q=query))

    return render_template('index.html')


@app.get('/faq')
@login_required
def faq():
    faq_items = [
        {
            'question': 'How does SmartBuy choose the best platform?',
            'answer': 'The system compares the available demo prices across Flipkart, Meesho, and Amazon, then highlights the lowest valid price with its platform.',
        },
        {
            'question': 'Why do some products show only one platform?',
            'answer': 'Your current demo dataset has limited matches for Meesho and Amazon, so some searches only have one valid listing to compare.',
        },
        {
            'question': 'How does AI Deal Advisor work?',
            'answer': 'It reads your search intent like gaming, camera, battery, and budget, then ranks products by value, rating, and relevance instead of only price.',
        },
        {
            'question': 'Are price trends real?',
            'answer': 'The trend graph uses simulated historical and predicted prices, designed to look realistic for project demonstration.',
        },
        {
            'question': 'Will my account stay saved after reopening the app?',
            'answer': 'Yes. Login, signup, alerts, and saved products are now stored in the permanent SQLite database file.',
        },
    ]
    return render_template('faq.html', faq_items=faq_items)


@app.get('/results')
@login_required
def results():
    query = request.args.get('q', '').strip().lower()
    context = build_dashboard_context(query, session['user_id'])
    top_products = context['products'][:4]
    return render_template(
        'results.html',
        products=context['products'],
        top_products=top_products,
        advisor_picks=context['advisor_picks'],
        query=query,
    )


@app.route('/cart')
@login_required
def cart():
    cart_items = build_cart_items(session['user_id'])
    cart_total = sum(float(item['best_price']) * item.get('quantity', 1) for item in cart_items)
    return render_template('cart.html', cart_items=cart_items, cart_total=cart_total)


@app.get('/buy-now')
@login_required
def buy_now_redirect():
    platform = request.args.get('platform', '').strip().lower()
    product_name = request.args.get('product', '').strip()
    price = request.args.get('price', '').strip()
    if not product_name:
        flash('Product link is not available right now.', 'warning')
        return redirect(url_for('home'))

    candidate_platforms = [platform] if platform else [item[0] for item in get_platform_candidates(product_name, platform, price)]

    for candidate_platform in candidate_platforms:
        resolved_url = resolve_actual_product_url(candidate_platform, product_name)
        if resolved_url:
            return redirect(resolved_url)

    if platform == 'meesho':
        alternate_candidates = [
            candidate_platform
            for candidate_platform, _candidate_price in get_platform_candidates(product_name, platform, price)
            if candidate_platform != 'meesho'
        ]

        for alternate_platform in alternate_candidates:
            resolved_url = resolve_actual_product_url(alternate_platform, product_name)
            if resolved_url:
                flash(
                    f'Meesho did not return a real phone page for this product, so the app opened {alternate_platform.title()} instead.',
                    'warning',
                )
                return redirect(resolved_url)

        for alternate_platform in alternate_candidates:
            fallback_url = build_platform_link(alternate_platform, product_name)
            if fallback_url:
                flash(
                    f'Meesho only matched accessory listings for this product, so the app opened {alternate_platform.title()} search instead.',
                    'warning',
                )
                return redirect(fallback_url)

        flash('Meesho did not return a valid phone listing for this product.', 'warning')
        return redirect(url_for('results', q=product_name.lower()))

    fallback_platform = platform or 'flipkart'
    fallback_url = build_platform_link(fallback_platform, product_name)
    if fallback_url:
        flash(f'Direct product page was not found, so the app opened {fallback_platform.title()} search for this product.', 'warning')
        return redirect(fallback_url)

    flash('Product link is not available right now.', 'warning')
    return redirect(url_for('home'))


@app.get('/search-phone')
@login_required
def search_phone_redirect():
    platform = request.args.get('platform', '').strip().lower()
    product_name = request.args.get('product', '').strip()

    if not product_name:
        flash('Product link is not available right now.', 'warning')
        return redirect(url_for('home'))

    resolved_url = resolve_actual_product_url(platform, product_name)
    if resolved_url:
        return redirect(resolved_url)

    if platform == 'meesho':
        alternate_candidates = [
            candidate_platform
            for candidate_platform, _candidate_price in get_platform_candidates(product_name, platform, None)
            if candidate_platform != 'meesho'
        ]

        for alternate_platform in alternate_candidates:
            alternate_url = resolve_actual_product_url(alternate_platform, product_name)
            if alternate_url:
                flash(
                    f'Meesho did not return a real phone page for this product, so the app opened {alternate_platform.title()} instead.',
                    'warning',
                )
                return redirect(alternate_url)

        for alternate_platform in alternate_candidates:
            alternate_search = build_platform_link(alternate_platform, product_name)
            if alternate_search:
                flash(
                    f'Meesho only matched accessory listings for this product, so the app opened {alternate_platform.title()} search instead.',
                    'warning',
                )
                return redirect(alternate_search)

        flash('Meesho did not return a valid phone listing for this product.', 'warning')
        return redirect(url_for('results', q=product_name.lower()))

    fallback_url = build_platform_link(platform, product_name)
    if fallback_url:
        flash(f'Direct phone page was not found, so the app opened {platform.title()} search instead.', 'warning')
        return redirect(fallback_url)

    flash('Product link is not available right now.', 'warning')
    return redirect(url_for('home'))


@app.route('/notifications')
@login_required
def notifications():
    cart_items = build_cart_items(session['user_id'])
    saved_notifications = build_notification_items(session['user_id'])
    return render_template(
        'notifications.html',
        cart_items=cart_items,
        saved_notifications=saved_notifications,
    )


@app.post('/save-product')
@login_required
def save_product():
    product_name = request.form.get('product_name', '').strip()
    platform = request.form.get('best_platform', '').strip().lower() or request.form.get('platform', '').strip().lower()
    price = request.form.get('best_price', '').strip() or request.form.get('price', '').strip()
    query = request.form.get('query', '').strip().lower()
    next_url = request.form.get('next_url', '').strip()

    if product_name and platform and price:
        db = get_db()
        db.execute(
            '''
            INSERT OR IGNORE INTO saved_products (user_id, product_name, platform, price)
            VALUES (?, ?, ?, ?)
            ''',
            (session['user_id'], product_name, platform, float(price)),
        )
        db.commit()
        flash('Product added to cart.', 'success')

    if next_url:
        return redirect(next_url)
    return redirect(url_for('results', q=query) if query else url_for('cart'))


@app.post('/cart/add')
@login_required
def add_to_cart():
    return save_product()


@app.post('/remove-saved-product')
@login_required
def remove_saved_product():
    saved_id = request.form.get('saved_id', '').strip() or request.form.get('item_key', '').strip()
    query = request.form.get('query', '').strip().lower()
    if saved_id:
        db = get_db()
        db.execute('DELETE FROM saved_products WHERE id = ? AND user_id = ?', (saved_id, session['user_id']))
        db.commit()
        flash('Product removed from cart.', 'info')
    return redirect(url_for('results', q=query) if query else url_for('cart'))


@app.post('/cart/remove')
@login_required
def remove_from_cart():
    return remove_saved_product()


@app.post('/save-alert')
@login_required
def save_alert():
    product_name = request.form.get('product_name', '').strip()
    target_price = request.form.get('target_price', '').strip()
    query = request.form.get('query', '').strip().lower()

    try:
        target_price_value = float(target_price)
    except ValueError:
        flash('Please enter a valid target price.', 'danger')
        return redirect(url_for('dashboard', q=query))

    if product_name:
        db = get_db()
        db.execute(
            '''
            INSERT INTO alerts (user_id, product_name, target_price)
            VALUES (?, ?, ?)
            ON CONFLICT(user_id, product_name)
            DO UPDATE SET target_price = excluded.target_price
            ''',
            (session['user_id'], product_name, target_price_value),
        )
        db.commit()
        flash('Alert saved for this product.', 'success')

    return redirect(url_for('results', q=query) if query else url_for('notifications'))


@app.post('/notifications/save')
@login_required
def save_notification():
    return save_alert()


@app.post('/remove-alert')
@login_required
def remove_alert():
    alert_id = request.form.get('alert_id', '').strip() or request.form.get('item_key', '').strip()
    query = request.form.get('query', '').strip().lower()
    if alert_id:
        db = get_db()
        db.execute('DELETE FROM alerts WHERE id = ? AND user_id = ?', (alert_id, session['user_id']))
        db.commit()
        flash('Alert removed.', 'info')
    return redirect(url_for('results', q=query) if query else url_for('notifications'))


@app.post('/notifications/remove')
@login_required
def remove_notification():
    return remove_alert()


with app.app_context():
    init_db()


if __name__ == '__main__':
    app.run(debug=True)
