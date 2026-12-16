import os, sqlite3, secrets, hmac, time
from collections import Counter
from io import BytesIO
from unicodedata import normalize
from PIL import Image, ImageOps
from pillow_heif import register_heif_opener
from flask import Response, Flask, flash, request, session, redirect, render_template_string, abort, url_for
from werkzeug.security import generate_password_hash, check_password_hash
register_heif_opener(thumbnails=False)
app=Flask(__name__)
FLOWER_NAMES = {
 '菊': ('菊', 'キク', 'スプレーマム', 'ピンポンマム'),
 'メリア': ('メリア', 'アルストロメリア', 'アルストロ'),
 'ストック': ('ストック',),
 'バラ': ('バラ', '薔薇'),
 'カーネーション': ('カーネーション',),
 'ユリ': ('ユリ', '百合'),
 'トルコキキョウ': ('トルコキキョウ', 'トルコ桔梗', 'リシアンサス'),
 'ガーベラ': ('ガーベラ',),
}
PRODUCT_CATEGORY_GROUPS = {
 '切り花': (
  *FLOWER_NAMES, '小菊', 'スプレー菊', 'ピンポンマム', 'スプレーバラ',
  'スプレーカーネーション', 'チューリップ', 'ラナンキュラス', 'ダリア',
  'アネモネ', 'スイートピー', 'フリージア', '金魚草', 'スターチス',
  'ハイブリッドスターチス', 'かすみ草', 'デルフィニウム', 'ラークスパー',
  'シャクヤク', 'ボタン', 'アジサイ', 'ヒマワリ', 'グラジオラス',
  'アイリス', 'カラー', 'アンスリウム', 'デンファレ', 'シンビジウム',
  'オンシジウム', 'コチョウラン', 'リンドウ', 'ケイトウ', 'ワレモコウ',
  'アスター', 'ヒペリカム', 'エリンジウム', 'ブルースター', 'マトリカリア',
  'スカビオサ', 'レースフラワー', 'アストランティア', 'ニゲラ',
  'クリスマスローズ', 'スイセン', 'センニチコウ', 'ゴデチア',
  'ソリダゴ', 'ソリダスター', 'ナデシコ', 'キキョウ', 'ハス',
  'プロテア', 'ピンクッション', 'リューカデンドロン', 'バンクシア',
  'ストレリチア', 'クルクマ', 'コスモス', 'ルピナス', 'ブプレウルム',
 ),
 '枝物・葉物・実物': (
  'サクラ', 'ウメ', 'モモ', 'レンギョウ', 'コデマリ', 'ユキヤナギ',
  'ドウダンツツジ', 'ミモザ', 'ユーカリ', '松', '南天', 'サンキライ',
  'ヒバ', 'ススキ', 'パンパスグラス', 'ドラセナ', 'モンステラ',
  'レザーファン', 'ルスカス', 'アイビー', 'アスパラガス', 'ハラン',
  'タマシダ', 'ヤツデ', '榊', '樒',
 ),
 'その他': ('仏花', '墓花', '洋花', '枝物', '葉物', '実物', '鉢', '観葉植物'),
}
PRODUCT_CATEGORIES = tuple(name for group in PRODUCT_CATEGORY_GROUPS.values() for name in group)


def product_categories(names):
 available = set(filter(None, names))
 defaults = [name for name in PRODUCT_CATEGORIES if name in available]
 return defaults + sorted(available.difference(PRODUCT_CATEGORIES))


def product_category_groups(names):
 groups = PRODUCT_CATEGORY_GROUPS.copy()
 custom_categories = sorted(set(filter(None, names)).difference(PRODUCT_CATEGORIES))
 if custom_categories:
  groups['追加済みの分類'] = custom_categories
 return groups


def classify_existing_products(c):
 c.execute('CREATE TABLE IF NOT EXISTS product_migrations (name TEXT PRIMARY KEY)')
 if not c.execute("INSERT OR IGNORE INTO product_migrations VALUES ('flower_categories')").rowcount:
  return
 products = c.execute("SELECT id, name FROM products WHERE category IN ('', '洋花', '仏花')").fetchall()
 for product in products:
  name = normalize('NFKC', product['name'] or '')
  if any(word in name for word in ('仏花', '墓花', '花束', 'ミックス', 'アソート')):
   continue
  matches = [category for category, names in FLOWER_NAMES.items() if any(word in name for word in names)]
  if len(matches) == 1:
   c.execute('UPDATE products SET category=? WHERE id=?', (matches[0], product['id']))


PRODUCT_GRADE_FIELDS = (
 ('quality_grade', '等級', ('特秀', '秀', '優', '良', 'A', 'B', 'C')),
 ('size_class', '階級', ('4L', '3L', '2L', 'L', 'M', 'S', '2S', *(f'{cm}cm' for cm in range(20, 121, 5)))),
)
PHOTO_LIMIT = 20 * 1024 * 1024
app.config["MAX_CONTENT_LENGTH"] = PHOTO_LIMIT + 64 * 1024
app.secret_key=os.environ.get('SECRET_KEY') or secrets.token_hex(32)
app.config.update(SESSION_COOKIE_HTTPONLY=True,SESSION_COOKIE_SAMESITE='Lax',SESSION_COOKIE_SECURE=(os.environ.get('HTTPS')=='1' or os.environ.get('RENDER')=='true'))
DB=os.environ.get('DB_PATH', '/var/data/market.db' if os.environ.get('RENDER')=='true' else 'market.db')
def db():
 c=sqlite3.connect(DB,timeout=15); c.row_factory=sqlite3.Row; return c
with db() as c:
 c.executescript('CREATE TABLE IF NOT EXISTS members(id TEXT PRIMARY KEY,name TEXT,pin TEXT,active INTEGER DEFAULT 1); CREATE TABLE IF NOT EXISTS products(id INTEGER PRIMARY KEY,name TEXT,cost INTEGER,price INTEGER,stock INTEGER); CREATE TABLE IF NOT EXISTS orders(id INTEGER PRIMARY KEY,member TEXT,product TEXT,qty INTEGER,price INTEGER,cost INTEGER,method TEXT,status TEXT DEFAULT "未確認",created TEXT DEFAULT CURRENT_TIMESTAMP); CREATE TABLE IF NOT EXISTS attempts(key TEXT PRIMARY KEY,n INTEGER,t REAL);')
 c.execute("""CREATE TABLE IF NOT EXISTS admin_credentials (
   id INTEGER PRIMARY KEY CHECK (id=1), password_hash TEXT NOT NULL, version INTEGER NOT NULL
 )""")
 c.execute('CREATE TABLE IF NOT EXISTS product_photos (product_id INTEGER PRIMARY KEY, jpeg BLOB NOT NULL)')
 if os.environ.get('DEMO')=='1' and os.environ.get('RENDER')!='true':
  c.execute('INSERT OR IGNORE INTO members VALUES(?,?,?,1)',('1001','テスト花店',generate_password_hash('1234')))
  c.execute('INSERT OR IGNORE INTO products(id,name,cost,price,stock) VALUES(1,"白菊",90,100,500)')
with db() as c:
 c.execute('BEGIN IMMEDIATE')
 for table,cols in [('products',{'origin':'TEXT DEFAULT ""','spec':'TEXT DEFAULT ""','photo':'TEXT DEFAULT ""','category':"TEXT NOT NULL DEFAULT ''", 'quality_grade':"TEXT NOT NULL DEFAULT ''", 'size_class':"TEXT NOT NULL DEFAULT ''"}),('orders',{'delivery':'TEXT DEFAULT ""','batch':'TEXT DEFAULT ""','note':'TEXT DEFAULT ""','receipt':'TEXT','product_id':'INTEGER'})]:
  existing={r['name'] for r in c.execute('PRAGMA table_info('+table+')')}
  for k,v in cols.items():
   if k not in existing:c.execute('ALTER TABLE '+table+' ADD COLUMN '+k+' '+v)
 c.execute('CREATE INDEX IF NOT EXISTS orders_receipt_idx ON orders(receipt)')
 classify_existing_products(c)
@app.before_request
def guard():
 if session.get('admin'):
  with db() as c:
   credentials = admin_credentials(c)
  if session.get('admin_version', 0) != (credentials['version'] if credentials else 0):
   session.clear()
 if 'csrf' not in session: session['csrf']=secrets.token_hex(24)
 if request.method=='POST' and not hmac.compare_digest(session['csrf'],request.form.get('csrf','')): abort(403)
def token(): return '<input type="hidden" name="csrf" value="'+session['csrf']+'">'
QUANTITY_CONTROLS = """
<style>
.quantity-editor{display:flex;align-items:end;flex-wrap:wrap;gap:8px;margin:8px 0}
.quantity-editor label{display:grid;gap:4px;margin:0;width:fit-content;font-weight:600}
.quantity-stepper{display:grid;grid-template-columns:44px 44px minmax(54px,85px) 44px 44px;gap:4px;align-items:stretch;max-width:100%}
.quantity-editor input[type=number]{width:100%;min-width:0;box-sizing:border-box;margin:0;text-align:center;font-size:18px;font-weight:700}
.quantity-editor button{margin:0;min-height:44px;min-width:44px}
.quantity-stepper button{width:44px;padding:0;font-size:15px}
.quantity-editor .quantity-save{min-width:60px}
.admin-product-stock-editor{grid-column:1/-1}
</style>
{% macro quantity_controls(amount, minimum, label, field_id) %}
 <input type="hidden" name="previous" value="{{amount}}">
 <div>
  <label for="{{field_id}}">{{label}}</label>
  <div class="quantity-stepper">
   <button type="button" class="secondary" aria-label="{{label}}を10本減らす" onclick="const n=this.form.elements.quantity;n.value=Math.max(Number(n.min),Number(n.value||n.min)-10)">−10</button>
   <button type="button" class="secondary" aria-label="{{label}}を1本減らす" onclick="this.form.elements.quantity.stepDown()">−1</button>
   <input type="number" id="{{field_id}}" name="quantity" min="{{minimum}}" max="10000000" step="1" value="{{amount}}" inputmode="numeric" aria-label="{{label}}" required>
   <button type="button" class="secondary" aria-label="{{label}}を1本増やす" onclick="this.form.elements.quantity.stepUp()">＋1</button>
   <button type="button" class="secondary" aria-label="{{label}}を10本増やす" onclick="const n=this.form.elements.quantity;n.value=Math.min(Number(n.max),Number(n.value||n.min)+10)">＋10</button>
  </div>
 </div>
 <button type="submit" class="quantity-save" aria-label="{{label}}を保存">保存</button>
{% endmacro %}
"""

def page(body, **kw):
 return render_template_string("""<!doctype html>
<html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{{ title|default('注文サイト') }} | 横浜磯子生花市場</title>
<meta name="theme-color" content="#143c29">
<meta name="apple-mobile-web-app-title" content="磯子生花市場">
<link rel="manifest" href="{{ url_for('static', filename='market.webmanifest') }}">
<link rel="apple-touch-icon" href="{{ url_for('static', filename='yif-icon-180.png') }}">
<link rel="stylesheet" href="{{ url_for('static', filename='market.css', v='product-list-columns') }}">
</head><body>
<a class="skip" href="#main">本文へ移動</a>
<header class="site-header"><div class="wrap">
<a class="brand" href="{{ url_for('home') }}" style="color:inherit;width:fit-content">
<img class="brand-mark" src="{{ url_for('static', filename='yif-icon-128.png') }}" alt="" width="44" height="44">
<span><span style="white-space:nowrap">横浜磯子生花市場</span><small>生花卸・会員注文</small></span>
</a></div></header>
<main id="main" class="wrap" tabindex="-1">"""+body+"""</main>
<footer class="site-footer">
 <div class="wrap">
  <div class="footer-main">
   <div>
    <p class="footer-company">有限会社 <span>横浜磯子生花市場</span></p>
    <p class="footer-description">生花卸・会員注文サイト</p>
   </div>
   <a class="footer-home" href="{{ url_for('contact') }}">お問い合わせ</a>
   <a class="footer-home" href="{{ url_for('home') }}">ホームへ戻る</a>
  </div>
  <p class="footer-copyright"><small>© 有限会社 横浜磯子生花市場</small></p>
 </div>
</footer>
</body></html>""", csrf=session['csrf'], **kw)

@app.get('/contact')
def contact():
 return page("""<h1>お問い合わせ</h1>
<p>お取引やご注文に関するお問い合わせを受け付けています。</p>
<form class="panel" method="post" action="https://formsubmit.co/judas.inc.ceo@gmail.com">
 <input type="hidden" name="_subject" value="横浜磯子生花市場｜サイトからのお問い合わせ">
 <input type="hidden" name="_next" value="{{ url_for('contact_sent', _external=True, _scheme='https') }}">
 <label for="contact-name">お名前・店舗名</label>
 <input id="contact-name" name="name" autocomplete="name" maxlength="100" required>
 <label for="contact-email">返信先メールアドレス</label>
 <input id="contact-email" name="email" type="email" autocomplete="email" maxlength="254" required>
 <label for="contact-message">お問い合わせ内容</label>
 <textarea id="contact-message" name="message" rows="7" maxlength="3000" required></textarea>
 <button type="submit">送信する</button>
</form>""", title='お問い合わせ')

@app.get('/contact/sent')
def contact_sent():
 return page("""<h1>お問い合わせを受け付けました</h1>
<p>内容を確認し、必要に応じてご入力のメールアドレスへご連絡します。</p>
<a class="secondary" href="{{ url_for('home') }}">ホームへ戻る</a>""", title='お問い合わせ受付')

def login_form(message=None):
 return page("""<div class="login-layout">
 <div class="login-intro">
 <p class="market-audience">花店・お取引先様専用</p><h1>生花のご注文</h1>
 <p>商品写真・単価・在庫を確認し、そのままご注文いただけます。</p>
 <p><a class="secondary" href="https://lin.ee/xHAutT5">LINEで友だち追加</a></p>
 <dl class="market-details"><div><dt>納品日</dt><dd>月・水・金</dd></div><div><dt>受け取り</dt><dd>市場引取・配達</dd></div></dl>
 </div>
 <form class="panel login" method="post" action="/login">
 <h2>会員ログイン</h2>
 {% if message %}<p class="error" role="alert">{{ message }}</p>{% endif %}
 <input type="hidden" name="csrf" value="{{csrf}}">
 <label for="member-id">会員番号</label><input id="member-id" name="id" autocomplete="username" autocapitalize="off" spellcheck="false" required>
 <label for="member-pin">暗証番号（4桁）</label><input id="member-pin" name="pin" type="password" inputmode="numeric" maxlength="4" autocomplete="current-password" required>
 <button>ログイン</button>
 <p class="help">会員番号や暗証番号が分からない場合は、市場スタッフにお尋ねください。</p>
 </form></div><p class="staff-link"><a href="/admin">市場スタッフ用 管理画面</a></p>""", title='会員ログイン', message=message)
@app.get('/')
def home():
 with db() as c:
  m=c.execute('SELECT * FROM members WHERE id=? AND active=1',(session.get('member',''),)).fetchone()
  if not m:return login_form()
  products = c.execute('SELECT * FROM products').fetchall()
  category_counts = Counter(p['category'] for p in products)
  category_groups = product_category_groups(category_counts)
  return page("""<nav class="account" aria-label="会員メニュー"><strong>{{m.name}} 様</strong><div>
  <a class="secondary" href="/history">注文履歴</a><form method="post" action="/logout"><input type="hidden" name="csrf" value="{{csrf}}"><button class="secondary">ログアウト</button></form></div></nav>
  <div class="catalog-heading"><h1>生花の商品一覧</h1></div>{% for message in get_flashed_messages() %}<p class="error" role="alert">{{message}}</p>{% endfor %}
  {% if products %}
  <style>
  .catalog-product-list .product{grid-template-columns:minmax(0,1fr) 142px;align-items:center;padding:.65rem .55rem}
  .catalog-product-list .product[hidden]{display:none}
  .catalog-product-list .product > img{display:none}
  .catalog-product-list .product-details h2{margin:0;font-size:1.08rem;overflow-wrap:anywhere}
  .catalog-product-list .product-details > p{display:inline;margin:0 .25rem 0 0;font-size:.78rem}
  .catalog-product-list .catalog-product-quantity{grid-column:2;display:grid;justify-items:center;gap:.1rem}
  .catalog-product-list .quantity{width:142px;gap:3px}
  .catalog-product-list .quantity input{min-width:0;padding:0;font-size:1.1rem;font-weight:700}
  @media(min-width:540px){
    .catalog-product-list .product{grid-template-columns:3.4rem minmax(0,1fr) 142px;gap:.65rem}
    .catalog-product-list .product > img{display:block;grid-column:1}
    .catalog-product-list .product-details{grid-column:2}
    .catalog-product-list .catalog-product-quantity{grid-column:3}
  }
  </style>
  <div class="catalog-search" hidden>
  <label for="catalog-category">花の種類で絞り込む</label>
  <select id="catalog-category">
   <option value="">すべての種類</option>
   {% for group, names in category_groups.items() %}
   <optgroup label="{{ group }}">
    {% for name in names %}<option value="{{ name }}">{{ name }}（{{ category_counts[name] }}件）</option>{% endfor %}
   </optgroup>
   {% endfor %}
  </select>
  <label for="product-search">商品を探す</label><input type="search" id="product-search" placeholder="商品名・産地・等級・階級"><p id="search-count" aria-live="polite">{{ products|length }}件の商品</p></div>
  <form class="order-form" method="post" action="/basket" id="order-form"><input type="hidden" name="csrf" value="{{csrf}}">
  <aside class="order-summary" hidden aria-label="選択中の商品"><div aria-live="polite"><span id="selected-quantity">0品・0本</span><strong id="selected-total">商品代 0円</strong></div><a class="secondary" href="#delivery-details">納品日を選ぶ</a></aside>
  <ul class="catalog-product-list" role="list" aria-label="掲載商品">{% for p in products %}<li class="product" data-search="{{p.name}} {{p.origin}} {{p.quality_grade}} {{p.size_class}}" data-category="{{p.category}}">
  {% if p.photo %}<img src="{{p.photo}}" alt="" loading="lazy">{% endif %}
  <div class="product-details"><h2>{{p.name}}</h2>
  {% if p.category %}<p class="product-category">{{p.category}}</p>{% endif %}
  {% if p.origin %}<p>{{p.origin}}</p>{% endif %}
  {% if p.quality_grade or p.size_class %}<p>{% if p.quality_grade %}等級 {{ p.quality_grade }}{% endif %}{% if p.size_class %}　階級 {{ p.size_class }}{% endif %}</p>{% endif %}
  <div class="catalog-product-price"><p class="price"><span>1本</span> {{'{:,}'.format(p.price)}}円</p>
  <p class="stock{% if not p.stock %} sold-out{% endif %}">{% if p.stock %}在庫 {{p.stock}}本{% else %}在庫なし{% endif %}</p></div></div>
  {% if p.stock %}<div class="catalog-product-quantity"><label for="quantity-{{p.id}}">注文数（本）<span class="visually-hidden"> {{p.name}}</span></label><div class="quantity"><button hidden type="button" data-step="-1" aria-label="{{p.name}}を1本減らす">−</button><input id="quantity-{{p.id}}" name="q_{{p.id}}" data-price="{{p.price}}" type="number" inputmode="numeric" min="0" max="{{p.stock}}" value="0"><button hidden type="button" data-step="1" aria-label="{{p.name}}を1本増やす">＋</button></div></div>{% endif %}
  </li>{% endfor %}</ul>
  <div class="panel delivery" id="delivery-details"><h2>納品日と受け取り方法</h2>
  <label for="delivery">希望納品日（月・水・金）</label><input id="delivery" type="date" name="delivery" required>
  <label for="method">受け取り方法</label><select id="method" name="method"><option>市場引取</option><option>配達</option></select>
  <label for="note">備考（任意）</label><input id="note" name="note" maxlength="500">
  <button>注文内容を確認する</button></div></form>
  <p><a class="secondary" href="https://lin.ee/xHAutT5">LINEで友だち追加</a></p>
  <script src="{{ url_for('static', filename='order.js', v='catalog-categories') }}" defer></script>
  {% else %}<p class="panel">現在、掲載中の商品はありません。</p>{% endif %}""", title='商品一覧', m=m, products=products, category_groups=category_groups, category_counts=category_counts)

@app.post('/basket')
def basket():
 if not session.get('member'):abort(403)
 with db() as c:
  if not c.execute('SELECT 1 FROM members WHERE id=? AND active=1',(session['member'],)).fetchone():abort(403)
  items=[]
  try:
   for k,v in request.form.items():
    if not k.startswith('q_') or not int(v):continue
    p=c.execute('SELECT * FROM products WHERE id=?',(int(k[2:]),)).fetchone();q=int(v)
    if not p or q<1 or q>p['stock']:abort(400)
    items.append((p,q))
  except ValueError:abort(400)
  if not items:
   flash('注文する商品を1品以上選び、本数を入力してください。')
   return redirect('/')
  session['order_token'] = secrets.token_hex(16)
  return page('''<h1>注文内容の確認</h1><ol class="order-steps" aria-label="注文の流れ"><li>商品を選ぶ</li><li aria-current="step">注文確認</li><li>受付完了</li></ol><p>内容を確認し、下のボタンで注文を確定してください。</p><form method="post" action="/confirm"><input type="hidden" name="csrf" value="{{csrf}}"><input type="hidden" name="order_token" value="{{order_token}}">{% for p,q in items %}<section class="review-line"><strong>{{p.name}}</strong><span>{{q}}本 × {{'{:,}'.format(p.price)}}円</span><strong>{{'{:,}'.format(p.price*q)}}円</strong><input type="hidden" name="q_{{p.id}}" value="{{q}}"><input type="hidden" name="price_{{p.id}}" value="{{p.price}}"></section>{% endfor %}<p class="price">合計 {{'{:,}'.format(total)}}円</p><p>納品日 {{delivery}}<br>受け取り方法 {{method}}{% if note %}<br>備考 {{note}}{% endif %}</p><input type="hidden" name="delivery" value="{{delivery}}"><input type="hidden" name="method" value="{{method}}"><input type="hidden" name="note" value="{{note}}"><button>注文を確定する</button></form><a class="secondary" href="/">商品一覧へ戻る</a>''',items=items,order_token=session['order_token'],total=sum(p['price']*q for p,q in items),delivery=request.form.get('delivery',''),method=request.form.get('method',''),note=request.form.get('note',''))
@app.post('/confirm')
def confirm():
 from datetime import date,datetime
 from zoneinfo import ZoneInfo
 try:
  delivery=date.fromisoformat(request.form['delivery'])
  if delivery<datetime.now(ZoneInfo('Asia/Tokyo')).date() or delivery.weekday() not in (0,2,4):return page('<p class="error" role="alert">納品日は本日以降の月・水・金からお選びください。</p><a class="secondary" href="/">商品一覧に戻る</a>'),400
  quantities={int(k[2:]):int(v) for k,v in request.form.items() if k.startswith('q_') and v!='0'}
 except (ValueError,KeyError):abort(400)
 method=request.form.get('method');note=request.form.get('note','')
 if not quantities or min(quantities.values())<1 or method not in ('市場引取','配達') or len(note)>500:abort(400)
 with db() as c:
  c.execute('BEGIN IMMEDIATE')
  m=c.execute('SELECT * FROM members WHERE id=? AND active=1',((request.form.get('customer') if session.get('admin') else session.get('member','')),)).fetchone()
  if not m:abort(403)
  batch = secrets.token_hex(16) if session.get('admin') else request.form.get('order_token')
  if not batch or (not session.get('admin') and batch != session.get('order_token')):
   abort(400)
  if c.execute('SELECT 1 FROM orders WHERE batch=? AND member=?', (batch, m['id'])).fetchone():
   return redirect('/history')
  items=[]
  for pid,q in quantities.items():
   p=c.execute('SELECT * FROM products WHERE id=?',(pid,)).fetchone()
   if not p or p['stock']<q:return '在庫不足です。商品一覧に戻ってください',409
   if not session.get('admin') and request.form.get('price_'+str(pid))!=str(p['price']):return '価格が変更されました。再度確認してください',409
   items.append((p,q))
  minute = datetime.now(ZoneInfo('Asia/Tokyo')).strftime('%Y%m%d%H%M')
  receipt = minute
  sequence = 1
  while c.execute('SELECT 1 FROM orders WHERE receipt=?', (receipt,)).fetchone():
   sequence += 1
   receipt = f'{minute}-{sequence:02d}'
  for p,q in items:
   c.execute('UPDATE products SET stock=stock-? WHERE id=?',(q,p['id']))
   c.execute('INSERT INTO orders(member,product,qty,price,cost,method,delivery,batch,note,receipt,product_id) VALUES(?,?,?,?,?,?,?,?,?,?,?)',(m['id'],p['name'],q,p['price'],p['cost'],method,delivery.isoformat(),batch,note,receipt,p['id']))
 if session.get('admin'):
  return redirect('/admin')
 flash(f'ご注文を受け付けました。受付番号 {receipt}')
 return redirect('/history')

def limited(c,key):
 r=c.execute('SELECT * FROM attempts WHERE key=?',(key,)).fetchone(); now=time.time()
 if r and now-r['t']<900 and r['n']>=5:return True
 c.execute('INSERT OR REPLACE INTO attempts VALUES(?,?,?)',(key,r['n']+1 if r and now-r['t']<900 else 1,r['t'] if r and now-r['t']<900 else now));return False
@app.post('/login')
def login():
 with db() as c:
  c.execute('BEGIN IMMEDIATE')
  key='member:'+request.form['id']
  if limited(c,key):return login_form('15分後にもう一度お試しください。'),429
  m=c.execute('SELECT * FROM members WHERE id=? AND active=1',(request.form['id'],)).fetchone()
  if not m or not check_password_hash(m['pin'],request.form['pin']):return login_form('会員番号と暗証番号を確認してください。'),401
  c.execute('DELETE FROM attempts WHERE key=?',(key,));session.clear();session['member']=m['id']
 return redirect('/')
@app.post('/logout')
def logout():session.clear();return redirect('/')
@app.get('/history')
def history():
 with db() as c:
  if not c.execute('SELECT 1 FROM members WHERE id=? AND active=1',(session.get('member',''),)).fetchone():abort(403)
  return page('<h1>注文履歴</h1>{% for message in get_flashed_messages() %}<p class="notice" role="status">{{message}}</p>{% endfor %}<a class="secondary" href="/">商品一覧に戻る</a>{% for o in orders %}<section>{{o.product}} × {{o.qty}}本<br>{{o.price*o.qty}}円 / {{o.status}}<br>納品日 {{o.delivery}} / {{o.method}}<br>受付番号 {{o.receipt or o.batch}}</section>{% else %}<p class="panel">まだ注文はありません。</p>{% endfor %}',title='注文履歴',orders=c.execute('SELECT * FROM orders WHERE member=? ORDER BY id DESC',(session['member'],)).fetchall())
def admin_credentials(c):
 return c.execute('SELECT password_hash, version FROM admin_credentials WHERE id=1').fetchone()

def admin_password_matches(password, credentials):
 if credentials:
  return check_password_hash(credentials['password_hash'], password)
 initial = os.environ.get('ADMIN_PASSWORD')
 return bool(initial and hmac.compare_digest(initial.encode(), password.encode()))

@app.route('/admin',methods=['GET','POST'])
def admin():
 if request.method=='POST':
  with db() as c:
   c.execute('BEGIN IMMEDIATE')
   if limited(c,'admin'):return '15分後に再試行してください',429
   credentials = admin_credentials(c)
   if not admin_password_matches(request.form.get('password', ''), credentials):
    return 'ログイン情報を確認してください', 403
   c.execute('DELETE FROM attempts WHERE key="admin"')
   version = credentials['version'] if credentials else 0
  session.clear()
  session.update(admin=True, admin_version=version)
  return redirect(url_for('admin'))
 if not session.get('admin'):
  return page("""<h1>管理者ログイン</h1>
{% for message in get_flashed_messages() %}<p class="notice" role="status">{{ message }}</p>{% endfor %}
<form method="post">
 <input type="hidden" name="csrf" value="{{ csrf }}">
 <label for="admin-password">管理パスワード</label>
 <input id="admin-password" type="password" name="password" autocomplete="current-password" required>
 <button>管理画面を開く</button>
</form>""", title='管理者ログイン')
 query = request.args.get('customer', '').strip()
 with db() as c:
  orders = c.execute("""SELECT o.*, m.name AS customer_name,
                               date(o.created, '+9 hours') AS received_day,
                               coalesce(o.qty * o.price, 0) AS line_total
                        FROM orders o LEFT JOIN members m ON m.id=o.member
                        ORDER BY received_day DESC, o.id DESC""").fetchall()
  if query:
   needle = query.casefold()
   orders = [order for order in orders
             if needle in (order['customer_name'] or '').casefold()
             or needle in (order['member'] or '').casefold()]
  orders_by_day = {}
  for order in orders:
   customers = orders_by_day.setdefault(order['received_day'], {})
   receipts = customers.setdefault(order['member'] or None, {})
   # Legacy orders use a batch token. Keep unlinked records separate.
   receipt_key = (order['receipt'] or order['batch'] or order['id'],
                  order['delivery'], order['method'], order['note'])
   receipts.setdefault(receipt_key, []).append(order)
  return page(QUANTITY_CONTROLS+'''<h3>市場管理</h3><a href="/admin/bulk">入荷を一括登録</a><p><a class="secondary" href="{{url_for('admin_products')}}">登録済み商品一覧</a> <a class="secondary" href="{{url_for('admin_product_form')}}">新しい商品を登録</a> <a class="secondary" href="{{url_for('admin_members')}}">会員登録</a> <a class="secondary" href="{{url_for('change_admin_password')}}">管理パスワード変更</a></p><p><a href="/phone">電話注文入力</a> ｜ <a href="/packing">納品日別仕分け</a></p><form method="post" action="/logout"><input type="hidden" name="csrf" value="{{csrf}}"><button>ログアウト</button></form><section aria-label="受注額と商品粗利"><p>累計受注額 <strong>{{ '{:,}'.format(sales) }}円</strong> ／ 累計商品粗利 <strong>{{ '{:,}'.format(gross) }}円</strong></p><a class="secondary" href="{{url_for('admin_daily_sales')}}">日別の受注額・粗利を見る</a></section><h2>日別の注文履歴</h2>
{% for message in get_flashed_messages() %}<p class="notice" role="status">{{message}}</p>{% endfor %}
<p>受付日（日本時間）の新しい順に表示します。</p>
<form class="order-customer-search" method="get" action="{{ url_for('admin') }}">
 <div>
  <label for="customer-search">注文者を探す</label>
  <input id="customer-search" type="search" name="customer" value="{{ query }}" placeholder="店舗名・会員番号">
 </div>
 <button>検索</button>
 {% if query %}<a href="{{ url_for('admin') }}">絞り込み解除</a>{% endif %}
</form>
{% for day, customers in orders_by_day.items() %}
<details class="panel"{% if loop.first or query or (day or 'unknown') == request.args.get('day') %} open{% endif %}>
 <summary><strong>{{ day or '受付日不明' }}</strong></summary>
{% for member, receipts in customers.items() %}
{% set customer_name = (receipts.values()|first)[0].customer_name %}
<details class="admin-order-group" open>
 <summary>
  <span class="admin-order-customer">{{ customer_name or ('会員番号 ' ~ member if member else '注文者不明') }}</span>
  {% if customer_name and member %}<span class="admin-order-label">会員番号 {{ member }}</span>{% endif %}
  <span class="admin-order-label">注文 {{ receipts|length }}件</span>
 </summary>
 {% for items in receipts.values() %}
 {% set order = items[0] %}
 <div class="admin-order-receipt">
  <div class="admin-receipt-heading">
   <strong>受付番号 {{ order.receipt or order.batch or '—' }}</strong>
   <strong>合計 {{ '{:,}'.format(items|sum(attribute='line_total')) }}円</strong>
  </div>
  <dl class="admin-order-details">
   <div><dt>納品日</dt><dd>{{ order.delivery or '—' }}</dd></div>
   <div><dt>受け取り</dt><dd>{{ order.method or '—' }}</dd></div>
   {% if order.note %}<div><dt>備考</dt><dd>{{ order.note }}</dd></div>{% endif %}
  </dl>
  {% for o in items %}
  <div id="order-line-{{o.id}}">
  <form class="admin-order" method="post" action="{{ url_for('status') }}">
   <input type="hidden" name="csrf" value="{{ csrf }}">
   <input type="hidden" name="id" value="{{ o.id }}">
   <input type="hidden" name="customer" value="{{ query }}">
   <div class="admin-order-heading">
    <strong>{{ o.product }} × {{ o.qty }}本</strong>
    {% set status_class = {'未確認': ' pending', '受付済': ' accepted'}.get(o.status, '') %}
    <span class="admin-order-status{{ status_class }}">{{ o.status }}</span>
   </div>
   {% if o.status != '完了' %}<button>次の処理へ</button>{% endif %}
  </form>
  {% if o.status != '取消' %}
  <form class="quantity-editor" method="post" action="{{url_for('update_order_quantity', order_id=o.id)}}">
   <input type="hidden" name="csrf" value="{{csrf}}">
   <input type="hidden" name="customer" value="{{query}}">
   {{ quantity_controls(o.qty, 1, '注文本数', 'order-qty-' ~ o.id) }}
  </form>
  {% endif %}
  </div>
  {% endfor %}
 </div>
 {% endfor %}
</details>
{% endfor %}
</details>
{% else %}
<p class="panel">{{ '該当する注文がありません。' if query else 'まだ注文がありません。' }}</p>
{% endfor %}''',orders_by_day=orders_by_day,query=query,sales=c.execute('SELECT coalesce(sum(qty*price),0) FROM orders').fetchone()[0],gross=c.execute('SELECT coalesce(sum(qty*(price-cost)),0) FROM orders').fetchone()[0])
@app.get('/admin/sales/daily')
def admin_daily_sales():
 if not session.get('admin'):
  return redirect(url_for('admin'))
 with db() as c:
  days = c.execute("""SELECT date(created, '+9 hours') AS day,
                            sum(qty * price) AS sales,
                            sum(qty * (price - cost)) AS gross
                     FROM orders
                     GROUP BY day
                     ORDER BY day DESC""").fetchall()
 return page('''<p><a href="{{ url_for('admin') }}">管理画面へ戻る</a></p>
<h1>日別の受注額・粗利</h1>
<p>注文を受け付けた日（日本時間）で集計</p>
{% if days %}
<table class="daily-sales">
 <thead><tr><th scope="col">受付日</th><th scope="col">受注額</th><th scope="col">商品粗利</th></tr></thead>
 <tbody>
 {% for row in days %}
  <tr>
   <th scope="row">{{ row.day or '日付不明' }}</th>
   <td>{{ '{:,}'.format(row.sales) if row.sales is not none else '—' }}</td>
   <td>{{ '{:,}'.format(row.gross) if row.gross is not none else '—' }}</td>
  </tr>
 {% endfor %}
 </tbody>
</table>
<p class="help">金額の単位は円です。</p>
{% else %}<p class="panel">まだ受注がありません。</p>{% endif %}''',
             title='日別の受注額・粗利', days=days)

def admin_password_form(error=None):
 return page("""<p><a href="{{ url_for('admin') }}">管理画面へ戻る</a></p>
<h1>管理パスワード変更</h1>
<p>変更後は、新しいパスワードでログインしてください。</p>
{% if error %}<p class="error" role="alert">{{ error }}</p>{% endif %}
<form method="post">
 <input type="hidden" name="csrf" value="{{ csrf }}">
 <label for="current-password">現在のパスワード</label>
 <input id="current-password" type="password" name="current_password" autocomplete="current-password" required>
 <label for="new-password">新しいパスワード（12〜128文字）</label>
 <input id="new-password" type="password" name="new_password" autocomplete="new-password" minlength="12" maxlength="128" required>
 <label for="confirm-password">新しいパスワード（確認）</label>
 <input id="confirm-password" type="password" name="confirm_password" autocomplete="new-password" minlength="12" maxlength="128" required>
 <button>パスワードを変更する</button>
</form>""", title='管理パスワード変更', error=error)

@app.route('/admin/password', methods=['GET', 'POST'])
def change_admin_password():
 if not session.get('admin'):
  if request.method == 'GET':
   return redirect(url_for('admin'))
  abort(403)
 if request.method == 'GET':
  return admin_password_form()

 current = request.form.get('current_password', '')
 new = request.form.get('new_password', '')
 if not 12 <= len(new) <= 128 or not new.strip():
  return admin_password_form('新しいパスワードは12〜128文字で入力してください。'), 400
 if new != request.form.get('confirm_password'):
  return admin_password_form('確認用のパスワードが一致しません。'), 400
 with db() as c:
  c.execute('BEGIN IMMEDIATE')
  credentials = admin_credentials(c)
  version = credentials['version'] if credentials else 0
  if session.get('admin_version', 0) != version:
   abort(403)
  if limited(c, 'admin-password-change'):
   return admin_password_form('15分後にもう一度お試しください。'), 429
  if not admin_password_matches(current, credentials):
   return admin_password_form('現在のパスワードを確認してください。'), 403
  if new == current:
   return admin_password_form('現在と異なるパスワードを入力してください。'), 400
  c.execute('INSERT OR REPLACE INTO admin_credentials VALUES (1, ?, ?)',
            (generate_password_hash(new), version + 1))
  c.execute('DELETE FROM attempts WHERE key IN (?, ?)', ('admin', 'admin-password-change'))
 session.clear()
 flash('管理パスワードを変更しました。新しいパスワードでログインしてください。')
 return redirect(url_for('admin'))

def read_quantity_fields(minimum):
 try:
  quantity = int(request.form.get('quantity', ''))
  previous = int(request.form.get('previous', ''))
 except ValueError:
  return None
 if minimum <= quantity <= 10000000 and previous >= minimum:
  return quantity, previous
 return None

@app.post('/admin/orders/<int:order_id>/quantity')
def update_order_quantity(order_id):
 if not session.get('admin'):abort(403)
 fields = read_quantity_fields(1)
 customer = request.form.get('customer', '')
 with db() as c:
  c.execute('BEGIN IMMEDIATE')
  order = c.execute("SELECT *, date(created, '+9 hours') AS received_day FROM orders WHERE id=?", (order_id,)).fetchone()
  if order is None:abort(404)
  back = url_for('admin', customer=customer, day=order['received_day'] or 'unknown', _anchor=f'order-line-{order_id}')
  if fields is None:
   flash('注文本数を1以上の整数で入力してください。')
   return redirect(back)
  quantity, previous = fields
  if order['qty'] != previous or order['status'] == '取消':
   flash('注文の内容が変更されています。現在の本数と状態を確認してください。')
   return redirect(back)
  difference = quantity - previous
  if not difference:
   return redirect(back)
  if order['product_id'] is not None:
   products = c.execute('SELECT id FROM products WHERE id=?', (order['product_id'],)).fetchall()
  else:
   products = c.execute('SELECT id FROM products WHERE name=? LIMIT 2', (order['product'],)).fetchall()
  if len(products) != 1:
   flash('注文と在庫の商品を特定できないため、本数を変更できません。')
   return redirect(back)
  product_id = products[0]['id']
  changed = c.execute('UPDATE products SET stock=stock-? WHERE id=? AND stock>=?', (difference, product_id, max(difference, 0)))
  if not changed.rowcount:
   flash('在庫が足りないため、注文本数を増やせません。')
   return redirect(back)
  c.execute('UPDATE orders SET qty=?, product_id=? WHERE id=?', (quantity, product_id, order_id))
 flash('注文本数を更新しました。')
 return redirect(back)

@app.post('/status')
def status():
 if not session.get('admin'):abort(403)
 with db() as c:c.execute("UPDATE orders SET status=CASE status WHEN '未確認' THEN '受付済' WHEN '受付済' THEN '仕分け済' ELSE '完了' END WHERE id=?",(request.form['id'],))
 query = request.form.get('customer', '').strip()
 return redirect(url_for('admin', customer=query) if query else url_for('admin'))
@app.errorhandler(413)
def photo_too_large(error):
 return page('<p>写真は20 MB以下にしてください。</p><a href="{{back}}">戻る</a>',back=url_for('admin_products' if request.endpoint == 'product' else 'admin')), 413

@app.get('/product-photo/<int:product_id>')
def product_photo(product_id):
 with db() as c:
  if not session.get('admin') and not c.execute(
      'SELECT 1 FROM members WHERE id=? AND active=1', (session.get('member'),)
  ).fetchone():
   abort(403)
  photo = c.execute('SELECT jpeg FROM product_photos WHERE product_id=?', (product_id,)).fetchone()
 if photo is None:
  abort(404)
 return Response(photo['jpeg'], mimetype='image/jpeg', headers={'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff'})

def encode_product_photo(upload):
 contents = upload.stream.read(PHOTO_LIMIT + 1)
 if len(contents) > PHOTO_LIMIT:
  abort(413)
 with Image.open(BytesIO(contents), formats=('JPEG', 'PNG', 'WEBP', 'HEIF')) as image:
  if image.width * image.height > 60_000_000:
   raise ValueError('Image dimensions exceed the processing limit')
  image.thumbnail((1600, 1600))
  image = ImageOps.exif_transpose(image).convert('RGBA')
  # Re-encode only pixels, dropping metadata such as GPS coordinates.
  jpeg = Image.new('RGB', image.size, 'white')
  jpeg.paste(image, mask=image.getchannel('A'))
  with BytesIO() as output:
   jpeg.save(output, format='JPEG', quality=85)
   return output.getvalue()

@app.get('/admin/products')
def admin_products():
 if not session.get('admin'):abort(403)
 query = request.args.get('q', '').strip()
 category = request.args.get('category', '')
 with db() as c:
  products = c.execute('SELECT * FROM products ORDER BY id DESC').fetchall()
 categories = product_categories(p['category'] for p in products)
 if category not in categories:
  category = ''
 if category:
  products = [p for p in products if p['category'] == category]
 if query:
  needle = query.casefold()
  products = [p for p in products
              if any(needle in (p[field] or '').casefold() for field in ('name', 'origin', 'quality_grade', 'size_class'))]
 return page(QUANTITY_CONTROLS+'''<nav class="account" aria-label="商品管理">
  <a href="{{ url_for('admin') }}">管理画面へ戻る</a>
  <a class="secondary" href="{{ url_for('admin_product_form') }}">＋ 新しい商品を登録</a>
</nav>
<h1>登録済み商品一覧</h1><a class="secondary" href="/admin/bulk">＋ 入荷を一括登録</a>
<style>
.admin-product-actions{grid-column:1/-1;display:flex;flex-wrap:wrap;gap:.35rem .8rem}
.admin-product-actions details{min-width:0;max-width:100%}
.admin-product-actions summary{width:fit-content;cursor:pointer;padding:.45rem .6rem;min-height:44px;border:1px solid var(--line);border-radius:.35rem;color:var(--deep);font-weight:700}
.quick-markup{display:flex;flex-wrap:wrap;align-items:end;gap:8px 12px;margin:0;padding:8px 12px;background:#eff7f1;border-radius:8px}
.quick-markup label{display:grid;gap:3px;margin:0;font-size:14px}
.quick-markup input[type=number]{width:105px;margin:0}
.quick-markup button{margin:0}
.quick-markup output{font-weight:600}
</style>
{% for message in get_flashed_messages() %}<p class="notice" role="status">{{message}}</p>{% endfor %}
<form class="panel admin-product-filters" method="get" action="{{ url_for('admin_products') }}">
  <div><label for="admin-product-search">商品を探す</label>
  <input id="admin-product-search" type="search" name="q" placeholder="商品名・産地・等級・階級" value="{{ query }}"></div>
  <div><label for="admin-product-category">商品分類</label>
  <select id="admin-product-category" name="category">
    <option value="">すべて</option>
    {% for name in categories %}<option value="{{ name }}" {% if category == name %}selected{% endif %}>{{ name }}</option>{% endfor %}
  </select></div>
  <button type="submit">絞り込む</button>
  {% if query or category %}<a class="secondary" href="{{ url_for('admin_products') }}">絞り込み解除</a>{% endif %}
</form>
<p class="admin-product-count">{{ products|length }}件を表示 · 新規登録順</p>
{% if products %}
<div class="admin-product-columns" aria-hidden="true">
  <span>商品名</span><span>販売単価</span><span>在庫</span><span></span>
</div>
<ul class="admin-product-list" role="list" aria-label="登録済みの商品">
{% for p in products %}
  <li class="admin-product">
    <div class="admin-product-info">
      {% if p.photo %}<img class="admin-product-thumb" src="{{ p.photo }}" alt="" width="56" height="56" loading="lazy">
      {% else %}<span class="admin-product-thumb admin-product-thumb-empty" aria-hidden="true">写真なし</span>{% endif %}
      <div>
        <h2 class="admin-product-name">{{ p.name }}</h2>
        <p class="admin-product-spec"><span class="admin-product-category">{{ p.category or '未分類' }}</span>
          {% if p.origin %}<span>{{ p.origin }}</span>{% endif %}
          {% if p.quality_grade %}<span>等級 {{ p.quality_grade }}</span>{% endif %}
          {% if p.size_class %}<span>階級 {{ p.size_class }}</span>{% endif %}
        </p>
      </div>
    </div>
    <p class="admin-product-value">
      <span class="admin-product-label">販売単価</span><strong id="selling-price-{{p.id}}">{{ '{:,}'.format(p.price) }}円</strong>
    </p>
    <p class="admin-product-value">
      <span class="admin-product-label">在庫</span>
      {% if p.stock %}<strong>{{ '{:,}'.format(p.stock) }}本</strong>
      {% else %}<strong class="admin-stock-empty">在庫なし</strong>{% endif %}
    </p>
    <a class="secondary admin-product-edit" href="{{ url_for('admin_product_form', product_id=p.id) }}"
       aria-label="{{ p.name }}を編集">編集</a>
    <div class="admin-product-actions">
    <details id="stock-{{p.id}}"><summary>在庫を変更</summary>
    <form class="quantity-editor admin-product-stock-editor" method="post" action="{{url_for('update_product_stock', product_id=p.id)}}">
      <input type="hidden" name="csrf" value="{{csrf}}">
      <input type="hidden" name="q" value="{{query}}">
      <input type="hidden" name="category" value="{{category}}">
      {{ quantity_controls(p.stock, 0, '在庫本数', 'stock-qty-' ~ p.id) }}
    </form></details>
    {% if p.cost > 0 %}
    <details><summary>上乗せ率を変更</summary>
    <form class="quick-markup" action="{{url_for('update_product_markup', product_id=p.id)}}" method="post">
      <input name="csrf" type="hidden" value="{{csrf}}">
      <input name="cost" type="hidden" value="{{p.cost}}">
      <input name="old_price" type="hidden" value="{{p.price}}">
      <span>原価 {{'{:,}'.format(p.cost)}}円</span>
      <label>上乗せ率（％）<input name="rate" type="number" inputmode="decimal" min="0" max="999" step="0.01" placeholder="例 5" required></label>
      <button type="submit">売価を更新</button>
      <output aria-live="polite" data-price="selling-price-{{p.id}}"></output>
    </form></details>
    {% endif %}
    </div>
  </li>
{% endfor %}
</ul>
<script>
const stockEditor = document.getElementById(location.hash.slice(1));
if (stockEditor?.matches('.admin-product-actions details')) stockEditor.open = true;
for(const form of document.querySelectorAll('.quick-markup')){
 const rate=form.elements.rate, button=form.querySelector('button'), status=form.querySelector('output');
 const yen=price=>Number(price).toLocaleString('ja-JP')+'円';
 rate.addEventListener('input',()=>{
  if(!rate.value||!rate.validity.valid){status.textContent='';return}
  const hundredths=Math.round(Number(rate.value)*100);
  const price=Math.ceil(Number(form.elements.cost.value)*(10000+hundredths)/10000);
  status.textContent='新しい売価 '+yen(price);
 });
 form.addEventListener('submit',async event=>{
  event.preventDefault();
  const data=new FormData(form);
  button.disabled=rate.disabled=true;
  try{
   const response=await fetch(form.action,{method:'POST',body:data,headers:{Accept:'application/json'}});
   const result=await response.json();
   if(!response.ok)throw Error(result.error);
   form.elements.old_price.value=result.price;
   document.getElementById(status.dataset.price).textContent=yen(result.price);
   status.textContent=yen(result.price)+'に更新しました';
  }catch(error){
   status.textContent=error instanceof SyntaxError?'ログイン状態を確認して再度お試しください。':error.message;
  }finally{button.disabled=rate.disabled=false}
 });
}
</script>
{% else %}
  <p>{{ '条件に合う商品がありません。' if query or category else '登録済みの商品はありません。' }}</p>
{% endif %}''',title='登録済み商品一覧',products=products,query=query,category=category,categories=categories)

@app.post('/admin/products/<int:product_id>/stock')
def update_product_stock(product_id):
 if not session.get('admin'):abort(403)
 back = url_for('admin_products', q=request.form.get('q', ''), category=request.form.get('category', ''), _anchor=f'stock-{product_id}')
 fields = read_quantity_fields(0)
 if fields is None:
  flash('在庫本数を0以上の整数で入力してください。')
  return redirect(back)
 quantity, previous = fields
 with db() as c:
  changed = c.execute('UPDATE products SET stock=? WHERE id=? AND stock=?', (quantity, product_id, previous))
 flash('在庫本数を更新しました。' if changed.rowcount else '在庫が変更されています。現在の本数を確認してください。')
 return redirect(back)

@app.post('/admin/products/<int:product_id>/markup')
def update_product_markup(product_id):
 if not session.get('admin'):abort(403)
 from decimal import Decimal
 import re
 raw = request.form.get('rate', '')
 if not re.fullmatch(r'[0-9]{1,3}(?:\.[0-9]{1,2})?', raw) or Decimal(raw) > 999:
  return jsonify(error='上乗せ率を0〜999％で入力してください。'),400
 try:
  cost = int(request.form.get('cost', ''))
  old_price = int(request.form.get('old_price', ''))
 except ValueError:
  return jsonify(error='商品一覧を開き直してください。'),400
 if cost <= 0 or old_price < 0:
  return jsonify(error='原価を確認してください。'),400
 hundredths = int(Decimal(raw)*100)
 price = (cost*(10000+hundredths)+9999)//10000
 if price > 10000000:
  return jsonify(error='販売単価は1,000万円以下にしてください。'),400
 with db() as c:
  changed = c.execute('UPDATE products SET price=? WHERE id=? AND cost=? AND price=?',
                      (price,product_id,cost,old_price))
  if not changed.rowcount:
   return jsonify(error='原価または売価が変更されています。一覧を更新してください。'),409
 if request.accept_mimetypes.best == 'application/json':
  return jsonify(price=price)
 flash('販売単価を更新しました。')
 return redirect(url_for('admin_products'))

@app.get('/admin/products/new')
@app.get('/admin/products/<int:product_id>/edit')
def admin_product_form(product_id=None):
 if not session.get('admin'):abort(403)
 p = None
 with db() as c:
  registered_categories = c.execute('SELECT DISTINCT category FROM products').fetchall()
  if product_id is not None:
   p = c.execute('SELECT * FROM products WHERE id=?', (product_id,)).fetchone()
   if p is None:
    abort(404)
 category_groups = product_category_groups(row['category'] for row in registered_categories)
 title = '商品を編集' if p else '新しい商品を登録'
 return page('''<p><a href="{{ url_for('admin_products') }}">登録済み商品一覧へ戻る</a></p>
<h1>{{ title }}</h1>
{% if p %}<p>{{ p.name }}</p>{% endif %}
<form method="post" action="/product" enctype="multipart/form-data"><input type="hidden" name="csrf" value="{{csrf}}"><input type="hidden" name="id" value="{{p.id if p else ''}}"><label>商品名<input name="name" required value="{{p.name if p else ''}}"></label><label>産地<input name="origin" value="{{p.origin if p else ''}}"></label>
{% for field, label, options in grade_fields %}
<label for="{{ field }}">{{ label }}</label>
<select id="{{ field }}" name="{{ field }}">
 <option value="">未指定</option>
 {% for option in options %}<option value="{{ option }}"{% if p and p[field] == option %} selected{% endif %}>{{ option }}</option>{% endfor %}
</select>
{% endfor %}
<label for="flower-category">商品分類（花の種類）</label>
<select id="flower-category" name="category">
 <option value="">分類を選択</option>
 {% for group, names in category_groups.items() %}
 <optgroup label="{{ group }}">
  {% for name in names %}<option value="{{ name }}"{% if p and p.category == name %} selected{% endif %}>{{ name }}</option>{% endfor %}
 </optgroup>
 {% endfor %}
</select>
<label for="custom-category">分類を新しく追加（任意）</label>
<input id="custom-category" name="custom_category" maxlength="60" placeholder="一覧にない花の種類">
<label>商品写真（20 MBまで）<input type="file" name="photo_file" accept="image/jpeg,image/png,image/webp,image/heic,image/heif,.heic,.heif"></label><label>原価<input name="cost" type="number" min="0" required value="{{p.cost if p else 0}}"></label><label>販売単価<input name="price" type="number" min="0" required value="{{p.price if p else 0}}"></label><label>在庫<input name="stock" type="number" min="0" required value="{{p.stock if p else 0}}"></label><button>{{'変更を保存' if p else '商品を登録'}}</button></form>
''', p=p, title=title, category_groups=category_groups, grade_fields=PRODUCT_GRADE_FIELDS)

@app.post('/product')
def product():
 if not session.get('admin'):abort(403)
 try:nums=[int(request.form[k]) for k in ('cost','price','stock')]
 except ValueError:abort(400)
 if min(nums)<0 or not request.form['name'].strip():abort(400)
 category = request.form.get('custom_category', '').strip() or request.form.get('category')
 if category is not None:
  category = category.strip()
  if len(category) > 60 or any(ord(char) < 32 or ord(char) == 127 for char in category):
   abort(400)
 if not category and not request.form['id']:
  abort(400)
 grades = tuple(request.form.get(field) for field, _, _ in PRODUCT_GRADE_FIELDS)
 for grade, (_, _, options) in zip(grades, PRODUCT_GRADE_FIELDS):
  if grade not in (None, '', *options):
   abort(400)
 upload = request.files.get('photo_file')
 jpeg = None
 if upload and upload.filename:
  try:
   jpeg = encode_product_photo(upload)
  except (OSError, ValueError, SyntaxError, RuntimeError, Image.DecompressionBombError):
   return page("""<p>写真を読み込めませんでした。JPEG・PNG・WebP・HEICの写真を選び直してください。</p><a href="{{url_for('admin_products')}}">登録済み商品一覧へ戻る</a>"""), 400
 with db() as c:
  vals=(request.form['name'],*nums,request.form.get('origin',''))
  product_id = request.form['id']
  if product_id:
   updated = c.execute('UPDATE products SET name=?,cost=?,price=?,stock=?,origin=?,category=COALESCE(?,category),quality_grade=COALESCE(?,quality_grade),size_class=COALESCE(?,size_class) WHERE id=?', (*vals, category, *grades, product_id))
   if not updated.rowcount:
    abort(404)
  else:
   product_id = c.execute('INSERT INTO products(name,cost,price,stock,origin,category,quality_grade,size_class) VALUES(?,?,?,?,?,?,?,?)', (*vals, category, *(grade or '' for grade in grades))).lastrowid
  if jpeg is not None:
   c.execute('INSERT OR REPLACE INTO product_photos (product_id,jpeg) VALUES (?,?)', (product_id,jpeg))
   c.execute('UPDATE products SET photo=? WHERE id=?', (f'/product-photo/{product_id}',product_id))
 flash('商品情報を保存しました。')
 return redirect(url_for('admin_products'))
def member_registration_form(error=None, member_id='', name=''):
 return page('''<a class="secondary" href="{{url_for('admin')}}">注文一覧に戻る</a>
<h1>会員登録</h1>
{% for message in get_flashed_messages() %}<p class="notice" role="status">{{message}}</p>{% endfor %}
{% if error %}<p class="error" role="alert">{{error}}</p>{% endif %}
<form method="post" action="{{url_for('member')}}">
 <input type="hidden" name="csrf" value="{{csrf}}">
 <label>会員番号<input name="id" value="{{member_id}}" required></label>
 <label>店舗名<input name="name" value="{{name}}" required></label>
 <label>暗証番号（4桁）<input type="password" name="pin" inputmode="numeric" autocomplete="new-password" pattern="[0-9]{4}" maxlength="4" required></label>
 <button>会員を登録</button>
</form>''',title='会員登録',error=error,member_id=member_id,name=name)

@app.get('/admin/members')
def admin_members():
 if not session.get('admin'):abort(403)
 return member_registration_form()

@app.post('/member')
def member():
 if not session.get('admin'):abort(403)
 member_id=request.form.get('id','').strip()
 name=request.form.get('name','').strip()
 pin=request.form.get('pin','')
 if not member_id or not name:
  return member_registration_form('会員番号と店舗名を入力してください。',member_id,name),400
 if len(pin)!=4 or not pin.isascii() or not pin.isdigit():
  return member_registration_form('暗証番号は半角数字4桁で入力してください。',member_id,name),400
 try:
  with db() as c:c.execute('INSERT INTO members VALUES(?,?,?,1)',(member_id,name,generate_password_hash(pin)))
 except sqlite3.IntegrityError:
  return member_registration_form('この会員番号はすでに登録されています。',member_id,name),409
 flash(f'{name}（会員番号 {member_id}）を登録しました。')
 return redirect(url_for('admin_members'))
@app.get('/phone')
def phone():
 if not session.get('admin'):abort(403)
 with db() as c:
  return page('''<a href="/admin">管理画面へ</a><h3>電話注文</h3><form method="post" action="/confirm"><input type="hidden" name="csrf" value="{{csrf}}"><label>店舗<select name="customer">{% for m in members %}<option value="{{m.id}}">{{m.name}}</option>{% endfor %}</select></label>{% for p in products %}<label>{{p.name}}（{{p.price}}円・残{{p.stock}}本）<input type="number" name="q_{{p.id}}" min="0" max="{{p.stock}}" value="0"></label>{% endfor %}<input type="date" name="delivery" required><select name="method"><option>市場引取</option><option>配達</option></select>備考<input name="note" maxlength="500"><button>電話注文を登録</button></form>''',members=c.execute('SELECT * FROM members WHERE active=1').fetchall(),products=c.execute('SELECT * FROM products').fetchall())
@app.get('/packing')
def packing():
 if not session.get('admin'):abort(403)
 d=request.args.get('delivery','')
 with db() as c:
  rows=c.execute('SELECT o.delivery,m.name,o.member,o.product,o.method,sum(o.qty) AS qty FROM orders o LEFT JOIN members m ON m.id=o.member WHERE (?="" OR o.delivery=?) AND o.status NOT IN ("取消","完了") GROUP BY o.delivery,o.member,o.product,o.method ORDER BY o.delivery,o.member,o.product',(d,d)).fetchall()
  return page('''<a href="/admin">管理画面へ</a><h3>納品日別仕分け一覧</h3><form><input type="date" name="delivery" value="{{d}}"><button>絞り込む</button></form>{% for r in rows %}<section>{{r.delivery}} / {{r.name or r.member}}<br>{{r.product}} × {{r.qty}}本 / {{r.method}}</section>{% else %}<p>対象注文なし</p>{% endfor %}''',rows=rows,d=d)
import csv, io, json, zipfile
from flask import jsonify

class BulkConflict(Exception):pass
@app.route('/admin/bulk', methods=['GET','POST'])
def bulk():
 if not session.get('admin'): return redirect('/admin') if request.method=='GET' else abort(403)
 if request.method=='GET':
  with db() as c:
   rows=[dict(p) for p in c.execute("SELECT id,name,category,quality_grade,size_class,origin,cost,price,stock,photo FROM products ORDER BY id DESC")]
  return page(BULK_PAGE,title='商品一括登録',items=rows,cats=PRODUCT_CATEGORIES,grades=PRODUCT_GRADE_FIELDS,nonce=secrets.token_hex(16))
 if 'file' in request.files or 'paste' in request.form:
  try:
   f=request.files.get('file')
   if f and f.filename.lower().endswith('.xlsx'):
    from openpyxl import load_workbook
    with zipfile.ZipFile(f.stream) as z:
     if sum(i.file_size for i in z.infolist())>24000000: raise ValueError
    f.stream.seek(0)
    book=load_workbook(f.stream,read_only=True,data_only=True,keep_links=False)
    sheet=book.active
    if (sheet.max_column or 0)>32:raise ValueError
    data=sheet.iter_rows(values_only=True,max_col=32)
   else:
    if f:
     raw=f.read(2000001)
     if len(raw)>2000000:raise ValueError
     try:s=raw.decode('utf-8-sig')
     except UnicodeError:s=raw.decode('cp932')
    else:s=request.form['paste']
    data=csv.reader(io.StringIO(s),delimiter='\t' if '\t' in s else ',')
   out=[]
   for i,row in enumerate(data):
    if i>500:raise ValueError
    row=[str(v if v is not None else '').strip() for v in row]
    while row and not row[-1]:row.pop()
    if not row or row[0] in ('商品名','品名'):continue
    if len(row)>8 or any(len(v)>150 for v in row):raise ValueError
    out.append(row)
   if not 1<=len(out)<=100:raise ValueError
   return jsonify(out)
  except Exception:
   return '読み込めません。指定の列順で、8列以内・商品100件以内にしてください。',400
 try:
  batch=json.loads(request.form['batch'])
  key=request.form['nonce']
  if len(key)!=32 or not isinstance(batch,list) or not 1<=len(batch)<=100:raise ValueError
  with db() as c:
   c.execute('BEGIN IMMEDIATE')
   c.execute('CREATE TABLE IF NOT EXISTS bulk_receipts(token TEXT PRIMARY KEY)')
   if c.execute('INSERT OR IGNORE INTO bulk_receipts VALUES(?)',(key,)).rowcount!=1:return '登録済みです。一覧を確認してください。',409
   seen=set()
   for i,r in enumerate(batch,1):
    name,cat,grade,size,origin,cost,qty,price,ref,old=r
    ident=(name,cat,grade,size,origin)
    if not name or not cat or len(cat)>60 or ident in seen or any(not isinstance(v,str) or len(v)>150 or not v.isprintable() for v in ident):raise ValueError
    seen.add(ident)
    if any(v and v not in g[2] for v,g in zip((grade,size),PRODUCT_GRADE_FIELDS)):raise ValueError
    if any(not isinstance(v,str) or not v.isdecimal() or not 0<int(v)<=10000000 for v in (cost,qty,price)):raise ValueError
    found=c.execute('SELECT * FROM products WHERE name=? AND category=? AND quality_grade=? AND size_class=? AND origin=?',ident).fetchall()
    if len(found)>1:raise BulkConflict(f'{i}行目に一致する商品が複数あります。商品一覧で確認してください。')
    if found:
     p=found[0]
     if ref!=p['id'] or old!=[p['stock'],p['cost'],p['price']]:raise BulkConflict(f'{i}行目の商品情報が変わりました。再読み込みしてください。')
     c.execute('UPDATE products SET stock=stock+?,cost=?,price=? WHERE id=?',(qty,cost,price,ref))
    else:
     if ref is not None:raise ValueError
     photo=c.execute("SELECT photo FROM products WHERE name=? AND category=? AND photo LIKE '/product-photo/%' ORDER BY id DESC LIMIT 1",(name,cat)).fetchone()
     c.execute('INSERT INTO products(name,category,quality_grade,size_class,origin,cost,stock,price,photo) VALUES(?,?,?,?,?,?,?,?,?)',(*ident,cost,qty,price,photo[0] if photo else ''))
  flash(f'{len(batch)}件の入荷を登録しました。')
  return 'ok'
 except BulkConflict as e:return Response(str(e),status=409,mimetype="text/plain")
 except (ValueError,TypeError,KeyError):
  return '入力内容、等階級、重複行を確認してください。',400

BULK_PAGE=r"""
<a href="/admin/products">← 登録済み商品一覧</a>
<h1>商品一括登録</h1>
<style>
#bulk input,#bulk select,#bulk button{width:auto;min-height:44px;margin:3px;padding:8px;font-size:16px;max-width:100%}
#bulk section{padding:16px;background:white;border:1px solid #ccdcd4;border-radius:14px;margin:14px 0}
#bulk textarea{width:100%;font-size:16px}
#bulk summary{cursor:pointer;padding:10px;font-weight:bold}
#bulk article{border:1px solid #ccdcd4;border-radius:14px;background:#fff;margin:12px 0;padding:16px}
#bulk .product-title{font-size:1.2rem;margin:0 0 4px;overflow-wrap:anywhere}
#bulk .product-fields{display:grid;grid-template-columns:repeat(auto-fit,minmax(135px,1fr));gap:8px;margin-top:12px}
#bulk .product-fields label{min-width:0;margin:0}
#bulk .product-fields input,#bulk .product-fields select{width:100%;min-width:0;box-sizing:border-box;margin:4px 0 0}
#bulk .product-name{grid-column:1/-1}
#bulk .product-prices{background:#eff7f1;border-radius:10px;padding:10px}
#bulk .product-actions{display:flex;justify-content:flex-end;margin-top:8px}
@media(max-width:520px){ #bulk .product-fields{grid-template-columns:repeat(2,minmax(0,1fr))}#bulk article{padding:12px}}
#bulk label{display:inline-flex;flex-direction:column;font-size:15px;margin:3px}
#bulk output{display:block;font-weight:bold;color:#12644d}
#bulk .remove{background:#854833;color:white}
#bulk footer{position:sticky;bottom:0;background:#eff7f1;padding:8px;color:#173d30}
</style>
<div id="bulk">
<section><b>登録済みの商品から選ぶ</b><br>
<input id="findFlower" placeholder="商品名・産地で検索"><button id="recent">最近の10件を追加</button>
<div id="choices" style="max-height:190px;overflow:auto"></div></section>
<section><details><summary>Excel・CSV・伝票の文字から取り込む</summary>
<p>左から 商品名、分類、等級、階級、産地、仕入単価、入荷本数、販売単価（省略可）。1回100件まで。Excelは選択中のシートを使用します。</p>
<input type="file" id="sheet" accept=".xlsx,.csv,.tsv">
</details></section>
<section><h2>大田花きの伝票写真から一括入力</h2>
<p>写真を選ぶか、下の欄に貼り付けると、品名・分類・等階級・産地・仕入単価・入荷数量を取り込みます。</p>
<textarea id="billPaste" rows="2" aria-label="伝票写真の貼り付け" placeholder="ここに伝票写真を貼り付け"></textarea>
<input id="bill" type="file" accept="image/jpeg,image/png,image/webp">
<label>写真の向き<select id="billRotation">
<option value="auto">自動（縦長の伝票は左へ90°）</option>
<option value="0">回転なし</option><option value="-90">左へ90°</option>
<option value="90">右へ90°</option><option value="180">180°</option>
</select></label><button id="retryBill">読み取る</button>
<output id="state" aria-live="polite"></output>
<iframe hidden sandbox="allow-scripts" id="reader" srcdoc='
<script>
onmessage=async e=>{
 if(e.source!==parent||!e.data?.image)return;
 let w;
 try{
 let lib=document.createElement("script");
 lib.src="https://cdn.jsdelivr.net/npm/tesseract.js@5.1.1/dist/tesseract.min.js";
 await new Promise((ok,no)=>{lib.onload=ok;lib.onerror=no;document.head.append(lib)});
 w=await Tesseract.createWorker("jpn+eng",1,{cacheMethod:"none",errorHandler:()=>parent.postMessage({id:e.data.id,error:true},"*")});
 const headers=await w.recognize(e.data.original,{tessedit_pageseg_mode:3},{tsv:true});
 const body=await w.recognize(e.data.image,{tessedit_pageseg_mode:6},{tsv:true});
 parent.postMessage({id:e.data.id,headerTsv:headers.data.tsv,tsv:body.data.tsv,scale:e.data.scale},"*")
 }catch(err){parent.postMessage({id:e.data.id,error:true},"*")}
 finally{if(w)w.terminate()}
}
</script>'></iframe></section>
<section><details><summary>表の文字を貼り付ける</summary>
<p>Excelのセルやスマホの写真からコピーした文字を、下の例のようにタブかカンマで区切って貼り付けられます。</p>
<textarea id="paste" rows="4" placeholder="白菊,菊,秀,2L,愛知,80,200"></textarea>
<button id="readText">貼り付けた内容を追加</button></details></section>
<label>共通の上乗せ率（％）<input type="number" min="0" max="999" value="5" id="rate" style="width:90px"></label>
<button id="calc">全行の売価を再計算</button>
<p>商品ごとに上乗せ率を設定できます。空欄の行は共通の率を使います。売価は1円未満切り上げです。</p>
<p>同一商品は在庫に加算し、残っている在庫も今回の単価に更新します。入荷本数だけ入力してください。</p>
<datalist id="cats">{% for c in cats %}<option value="{{c}}">{% endfor %}</datalist>
<div id="lines"></div><button id="add">＋ 空行を追加</button>
<footer><strong id="total"></strong> <button id="save">確認して一括公開</button></footer></div>
<script>
const $=id=>document.getElementById(id), items={{items|tojson}}, grades={{grades|tojson}}, fields=['name','category','quality_grade','size_class','origin','cost','qty','price'], rows=[];
function button(parent,t,fn){let b=document.createElement('button');b.textContent=t;b.onclick=fn;parent.append(b);return b}
// 商品検索
function search(){
 let box=$('choices');box.replaceChildren();
 items.filter(p=>(p.name+' '+p.origin+' '+p.category).includes($('findFlower').value.trim())).slice(0,50).forEach(p=>button(box,'＋ '+[p.name,p.quality_grade,p.size_class,p.origin,'残'+p.stock].join(' '),()=>add(fields.map(k=>p[k]))))
}
$('findFlower').oninput=search;search();
let timer,scanId=0,billFile;
const importedBills=new Set();
function billAngle(mode,width,height){
 return mode==='auto'?(height>width?-90:0):Number(mode)
}
function cleanSlip(canvas){
 const width=canvas.width,height=canvas.height,ctx=canvas.getContext('2d');
 const source=ctx.getImageData(0,0,width,height);
 const blur=document.createElement('canvas');
 blur.width=width;blur.height=height;
 const blurContext=blur.getContext('2d');
 blurContext.filter='blur(10px)';
 blurContext.drawImage(canvas,0,0);
 const blurred=blurContext.getImageData(0,0,width,height).data;
 const ink=new Uint8Array(width*height),lines=new Uint8Array(ink.length);
 for(let i=0;i<ink.length;i++){
  const p=i*4,grey=(source.data[p]+source.data[p+1]+source.data[p+2])/3;
  const background=(blurred[p]+blurred[p+1]+blurred[p+2])/3;
  ink[i]=grey<background-12?1:0;
 }
 function eraseRules(length,count,stride,step,minimum){
  for(let row=0;row<count;row++){
   let start=0;
   const offset=row*step;
   for(let position=0;position<=length;position++){
    if(position<length&&ink[offset+position*stride])continue;
    if(position-start>=minimum){
     for(let along=start;along<position;along++){
      for(let side=Math.max(0,row-1);side<=Math.min(count-1,row+1);side++){
       lines[side*step+along*stride]=1
      }
     }
    }
    start=position+1;
   }
  }
 }
 eraseRules(width,height,1,width,Math.max(24,Math.round(width*0.031)));
 eraseRules(height,width,width,1,Math.max(18,Math.round(height*0.026)));
 for(let i=0;i<ink.length;i++){
  const p=i*4,value=ink[i]&&!lines[i]?0:255;
  source.data[p]=source.data[p+1]=source.data[p+2]=value;
 }
 ctx.putImageData(source,0,0);
 if(width>=2700)return canvas;
 const large=document.createElement('canvas');
 const factor=Math.min(2,2900/width);
 large.width=Math.round(width*factor);large.height=Math.round(height*factor);
 large.getContext('2d').drawImage(canvas,0,0,large.width,large.height);
 return large
}
async function scanBill(){
 const file=billFile;
 if(!file){$('state').textContent='伝票写真を選んでください。';return}
 const id=++scanId;
 $('state').textContent='読み取り中… 初回は日本語データの取得に時間がかかります。';
 clearTimeout(timer);
 timer=setTimeout(()=>{
  if(id!==scanId)return;
  scanId++;
  $('state').textContent='読み取りが時間切れになりました。もう一度「読み取る」を押してください。';
 },90000);
 try{
  const img=await createImageBitmap(file);
  try{
   if(id!==scanId)return;
   const angle=billAngle($('billRotation').value,img.width,img.height);
   const scale=Math.min(1,3200/Math.max(img.width,img.height));
   const width=Math.max(1,Math.round(img.width*scale));
   const height=Math.max(1,Math.round(img.height*scale));
   const canvas=document.createElement('canvas');
   const sideways=Math.abs(angle)===90;
   canvas.width=sideways?height:width;
   canvas.height=sideways?width:height;
   const ctx=canvas.getContext('2d');
   ctx.translate(canvas.width/2,canvas.height/2);
   ctx.rotate(angle*Math.PI/180);
   ctx.drawImage(img,-width/2,-height/2,width,height);
   const original=canvas.toDataURL('image/png');
   const processed=cleanSlip(canvas);
   $('reader').contentWindow.postMessage({id,original,image:processed.toDataURL('image/png'),scale:processed.width/canvas.width},'*')
  }finally{img.close()}
 }catch(err){
  if(id!==scanId)return;
  clearTimeout(timer);
  $('state').textContent='写真を開けませんでした。JPEGかPNGを選んでください。';
 }
}
$('bill').onchange=()=>{
 billFile=$('bill').files[0];scanBill()
};
$('billPaste').onpaste=e=>{
 const picture=Array.from(e.clipboardData?.items||[]).find(item=>item.kind==='file'&&item.type.startsWith('image/'));
 if(!picture)return;
 e.preventDefault();billFile=picture.getAsFile();scanBill()
};
$('retryBill').onclick=scanBill;
function readOtaSlip(tsv,headerTsv,scale=1){
 const clean=text=>text.normalize('NFKC').replace(/\s+/g,'');
 const integer=text=>{
  const normalized=text.replace(/[OＯ]/g,'0').replace(/^[|:;]+|[|:;]+$/g,'').replace(/[,，.]/g,'').replace(/[−–]/g,'-');
  return /^-?\d+$/.test(normalized)?Number(normalized):NaN
 };
 function wordBoxes(data,ratio){
 return (data||'').split('\n').map(line=>{
  const [level,,,,,,left,top,width,height,,text]=line.split('\t');
  return {level,x:(Number(left)+Number(width)/2)/ratio,y:(Number(top)+Number(height)/2)/ratio,h:Number(height)/ratio,text:clean(text||'')};
 }).filter(word=>word.level==='5'&&word.text&&word.h>0);
 }
 function group(words,height){
 const bands=[];
 for(const word of words.sort((a,b)=>a.y-b.y)){
  const last=bands.at(-1);
  if(last&&word.y-last.y<height*0.65)last.words.push(word);
  else bands.push({y:word.y,words:[word]});
 }
 for(const band of bands)band.words.sort((a,b)=>a.x-b.x);
 return bands
 }
 const words=wordBoxes(tsv,scale);
 if(!words.length)return {products:[],issues:[],error:'伝票の文字位置を読み取れませんでした。'};
 const height=words.map(w=>w.h).sort((a,b)=>a-b)[Math.floor(words.length/2)];
 const bands=group(words,height);
 const labels=['品目','色','品名','等階級','入数','口数','単価','金額','産地名'];
 function locate(words){
  let cursor=0;
  return labels.map(label=>{
   for(let i=cursor;i<words.length;i++){
    let phrase='';
    for(let j=i;j<Math.min(i+5,words.length);j++){
     phrase+=words[j].text;
     if(phrase===label||(label==='産地名'&&phrase==='産地')){
      cursor=j+1;return (words[i].x+words[j].x)/2;
     }
     if(!label.startsWith(phrase))break;
    }
   }
   return null;
  })
 }
 const header=[...group(wordBoxes(headerTsv,1),height),...bands].find(b=>locate(b.words).every(x=>x!==null));
 if(!header)return {products:[],issues:[],error:'大田花きの明細の見出しを確認できませんでした。表全体を入れて撮り直してください。'};
 const x=locate(header.words);
 const boundaries=x.slice(1).map((right,i)=>x[i]+(right-x[i])*(i>=4&&i<=6?0.65:0.5));
 const originLeft=x[8]-(x[7]-x[6])*0.65;
 const originRight=x[8]+(x[7]-x[6])*1.25;
 const gradeOptions=grades[0][2],sizeOptions=grades[1][2];
 const products=new Map(),issues=[];
 let bodyRows=0,returns=0,net=0,expected=null;
 function cell(words,min,max){return words.filter(w=>w.x>=min&&w.x<max).map(w=>w.text).join('')}
 for(const band of bands.filter(b=>b.y>header.y+height*0.6)){
  const line=band.words.map(w=>w.text).join('');
  if(/ページ合計/.test(line)){
   expected=integer(cell(band.words,boundaries[6],x[7]+(x[7]-x[6])*0.7));break
  }
  const sku=cell(band.words,-Infinity,x[0]-(x[1]-x[0])*0.52).match(/[A-Z][0-9O]{6}/i)?.[0];
  const value=i=>cell(band.words,i===0?x[0]-(x[1]-x[0])*0.52:boundaries[i-1],i===7?x[7]+(x[7]-x[6])*0.7:boundaries[i]);
  let [count,lots,cost,amount]=[4,5,6,7].map(i=>integer(value(i)));
  if((!Number.isSafeInteger(count)||!Number.isSafeInteger(lots))&&cost>0&&Number.isSafeInteger(amount)){
   const combined=(value(4)+value(5)).replace(/[OＯ]/g,'0').replace(/[|:;,.]/g,'');
   const splits=[];
   for(let pos=1;pos<combined.length;pos++){
    const left=integer(combined.slice(0,pos)),right=integer(combined.slice(pos));
    if(left>0&&right!==0&&left*right*cost===amount)splits.push([left,right])
   }
   if(splits.length===1)[count,lots]=splits[0]
  }
  if(!sku&&[count,lots,cost,amount].filter(Number.isSafeInteger).length<3)continue;
  bodyRows++;
  if(![count,lots,cost,amount].every(Number.isSafeInteger)||count<=0||cost<=0||count*lots*cost!==amount){
   issues.push((sku||'明細'+bodyRows)+' 数量・単価・金額を照合できません');continue
  }
  net+=amount;
  if(lots<0){returns++;continue}
  let category=value(0).replace(/^\d*[A-Z][0-9O]{5,8}/i,'');
  const cultivar=value(2);
  const spec=value(3);
  const origin=cell(band.words,originLeft,originRight).replace(/^\d+/, '');
  if(!category||!origin||lots===0||count*lots>10000000||cost>10000000){
   issues.push((sku||'明細'+bodyRows)+' 品目または産地を確認できません');continue
  }
  if(/ファレノ|胡蝶蘭/.test(category))category='胡蝶蘭';
  if(cultivar==='裏白')category='葉物';
  const grade=gradeOptions.find(option=>spec.startsWith(option))||'';
  const sizeText=spec.slice(grade.length).replace(/^(\d+)CM/i,'$1cm').replace(/^1M/i,'100cm');
  const lengths=sizeText.match(/^(\d{2,3})\b/);
  const size=sizeOptions.find(option=>sizeText.toLowerCase().startsWith(option.toLowerCase()))||
   (lengths&&sizeOptions.includes(lengths[1]+'cm')?lengths[1]+'cm':'');
  const detail=spec&&!size&&spec!==grade?'（'+spec+'）':'';
  const descriptiveColor=value(1);
  const name=[category,cultivar,descriptiveColor].filter(Boolean).filter((part,index,all)=>all.indexOf(part)===index).join(' ')+detail;
  const row=[name,category,grade,size,origin,String(cost),String(count*lots)];
  const key=JSON.stringify(row.slice(0,5));
  const previous=products.get(key);
  if(previous&&previous[5]!==row[5]){
   issues.push((sku||'明細'+bodyRows)+' 同じ商品に異なる仕入単価があります');continue
  }
  if(previous)previous[6]=String(Number(previous[6])+Number(row[6]));
  else products.set(key,row)
 }
 if(Number.isSafeInteger(expected)&&expected!==net)issues.push('ページ合計と読み取った金額の合計が一致しません');
 if(!Number.isSafeInteger(expected))issues.push('ページ合計を読み取れませんでした。明細の件数を照合してください');
 return {products:[...products.values()],issues,returns}
}
window.addEventListener('message',e=>{
 if(e.source!==$('reader').contentWindow||e.data?.id!==scanId)return;
 clearTimeout(timer);
 scanId++;
 if(e.data.error){$('state').textContent='読み取り機能を起動できませんでした。通信を確認して再試行してください。';return}
 const result=readOtaSlip(e.data.tsv,e.data.headerTsv,e.data.scale);
 if(!result.products.length){
  $('state').textContent=result.error||('商品行を取り込めませんでした。'+result.issues.join('／'));return
 }
 const key=JSON.stringify(result.products);
 if(importedBills.has(key)){$('state').textContent='この伝票は入力済みです。';return}
 const fresh=result.products.filter(row=>!rows.some(existing=>values(existing).slice(0,5).every((field,i)=>field===row[i])));
 if(rows.length+fresh.length>100){$('state').textContent='一括登録は合計100商品までです。';return}
 if(fresh.length<result.products.length)result.issues.push((result.products.length-fresh.length)+'件は同じ商品が入力済みです。在庫数を照合してください');
 fresh.forEach(row=>add(row));
 importedBills.add(key);
 const notice=[fresh.length+'商品を自動入力しました'];
 if(result.returns)notice.push('返品'+result.returns+'行を除外');
 if(result.issues.length)notice.push('要確認 '+result.issues.join('／'));
 $('state').textContent=notice.join('。')+'。数量・売価を確認して一括公開してください。';
});
$('recent').onclick=()=>items.slice(0,10).forEach(p=>add(fields.map(k=>p[k])));
function values(r){return r.inputs.map(x=>x.value.trim())}
function match(v){return items.find(p=>fields.slice(0,5).every((k,i)=>(p[k]||'')===v[i]))}
function refresh(){
 let n=0,sum=0;
 rows.forEach((r,i)=>{
 let v=values(r),p=match(v),q=Number(v[6])||0;
 n+=q;sum+=q*v[5];
 let photo=p||items.find(a=>a.name===v[0]&&a.category===v[1]&&a.photo?.startsWith('/product-photo/'));
 r.title.textContent=(i+1)+'. '+(v[0]||'商品名を入力');
 r.info.textContent=(p?'在庫 '+p.stock+' → '+(p.stock+q)+'本　旧売価 '+p.price+'円':'新規 '+q+'本')+(photo?.photo?'　写真あり':'')+(+v[7]<+v[5]?'　⚠ 原価割れ':'');
 });
 $('total').textContent=rows.length+'件 ／ '+n+'本 ／ 仕入 '+sum.toLocaleString()+'円';
}
function calc(r){
 const rate=r.rate.value===''?$('rate'):r.rate;
 if(r.rate.validity.badInput||!rate.checkValidity())return;
 const cost=r.inputs[5].value;
 const hundredths=Math.round(Number(rate.value)*100);
 r.inputs[7].value=cost?Math.ceil(Number(cost)*(10000+hundredths)/10000):'';
}
function add(v=[]){
 if(rows.length>=100)return alert('100件までです');
 if(v[0]&&v[6]===undefined&&v.length===8&&rows.some(r=>values(r).slice(0,5).every((s,i)=>s===(v[i]||'')))&&!v[6])return;
 let box=document.createElement('article'),r={inputs:[],title:document.createElement('h2'),info:document.createElement('output'),rate:document.createElement('input')};
 const identity=document.createElement('div'),prices=document.createElement('div'),actions=document.createElement('div');
 r.title.className='product-title';
 identity.className='product-fields';
 prices.className='product-fields product-prices';
 actions.className='product-actions';
 box.append(r.title,r.info,identity,prices,actions);
 const rateLabel=document.createElement('label');
 rateLabel.textContent='上乗せ率（％）';
 r.rate.type='number';
 r.rate.min='0';
 r.rate.max='999';
 r.rate.step='0.01';
 r.rate.placeholder='共通';

 r.rate.oninput=()=>{calc(r);refresh()};
 rateLabel.append(r.rate);
 ['商品名','分類','等級','階級','産地','仕入単価','入荷本数','販売単価'].forEach((t,i)=>{
 let l=document.createElement('label'),g=grades[i-2],x=document.createElement(g?'select':'input');
 l.textContent=t;
 if(g){let opts=['',...g[2]];if(v[i]&&!opts.includes(v[i]))opts.push(v[i]);opts.forEach(s=>x.add(new Option(s||'指定なし',s)))}
 else{if(i===1)x.setAttribute('list','cats');if(i>=5){x.type='number';x.min=1;x.max=10000000}}
 x.value=v[i]??'';x.required=i<2||i>=5;
 x.oninput=()=>{if(i===5)calc(r);refresh()};
 if(i===0)l.className='product-name';
 const group=i<5?identity:prices;
 if(i===7)group.append(rateLabel);
 r.inputs.push(x);l.append(x);group.append(l)
 });
 button(actions,'外す',()=>{rows.splice(rows.indexOf(r),1);box.remove();refresh()}).className='remove';
 $('lines').append(box);rows.push(r);if(!v[7])calc(r);refresh()
}
$('add').onclick=()=>add();
$('calc').onclick=()=>{
 if(!$('rate').reportValidity()||rows.some(r=>!r.rate.reportValidity()))return;
 rows.forEach(calc);refresh()
};
async function send(k,v){
 let data=new FormData();data.append('csrf',{{csrf|tojson}});data.append('nonce',{{nonce|tojson}});data.append(k,v);
 let a=await fetch('/admin/bulk',{method:'POST',body:data}),s=await a.text();
 if(!a.ok)throw Error(s.startsWith('<')?'ログイン状態と入力内容をご確認ください':s);
 return s
}
async function read(k,v){try{let list=JSON.parse(await send(k,v));if(list.length+rows.length>100)throw Error('合計100件までです');list.forEach(a=>add(a))}catch(e){alert(e.message)}}
$('sheet').onchange=e=>{if(e.target.files.length)read('file',e.target.files[0]);e.target.value=''};
$('readText').onclick=()=>read('paste',$('paste').value);
$('save').onclick=async()=>{
 if(!rows.length)return alert('商品を追加してください');
 let data=[];
 for(let r of rows){
 if(!r.rate.reportValidity()||r.inputs.some(x=>!x.reportValidity()))return;
 let v=values(r),p=match(v);
 for(let j=0;j<2;j++)if(v[j+2]&&!grades[j][2].includes(v[j+2]))return alert(v[0]+' の等階級を選び直してください');
 data.push([...v,p?.id??null,p?[p.stock,p.cost,p.price]:null])
 }
 if(!confirm($('total').textContent+'\n既存商品は在庫加算・単価更新、新規商品は追加します。公開しますか？'))return;
 $('save').disabled=true;
 try{if(await send('batch',JSON.stringify(data))==='ok')location.replace('/admin/products')}
 catch(e){alert(e.message);$('save').disabled=false}
};
</script>"""

if __name__=='__main__':app.run(host='127.0.0.1',port=5000)
