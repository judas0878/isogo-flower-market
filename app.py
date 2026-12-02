import os, sqlite3, secrets, hmac, time
from io import BytesIO
from PIL import Image, ImageOps
from pillow_heif import register_heif_opener
from flask import Response, Flask, request, session, redirect, render_template_string, abort
from werkzeug.security import generate_password_hash, check_password_hash
register_heif_opener(thumbnails=False)
app=Flask(__name__)
PHOTO_LIMIT = 20 * 1024 * 1024
app.config["MAX_CONTENT_LENGTH"] = PHOTO_LIMIT + 64 * 1024
app.secret_key=os.environ.get('SECRET_KEY') or secrets.token_hex(32)
app.config.update(SESSION_COOKIE_HTTPONLY=True,SESSION_COOKIE_SAMESITE='Lax',SESSION_COOKIE_SECURE=(os.environ.get('HTTPS')=='1' or os.environ.get('RENDER')=='true'))
DB=os.environ.get('DB_PATH', '/var/data/market.db' if os.environ.get('RENDER')=='true' else 'market.db')
def db():
 c=sqlite3.connect(DB,timeout=15); c.row_factory=sqlite3.Row; return c
with db() as c:
 c.executescript('CREATE TABLE IF NOT EXISTS members(id TEXT PRIMARY KEY,name TEXT,pin TEXT,active INTEGER DEFAULT 1); CREATE TABLE IF NOT EXISTS products(id INTEGER PRIMARY KEY,name TEXT,cost INTEGER,price INTEGER,stock INTEGER); CREATE TABLE IF NOT EXISTS orders(id INTEGER PRIMARY KEY,member TEXT,product TEXT,qty INTEGER,price INTEGER,cost INTEGER,method TEXT,status TEXT DEFAULT "未確認",created TEXT DEFAULT CURRENT_TIMESTAMP); CREATE TABLE IF NOT EXISTS attempts(key TEXT PRIMARY KEY,n INTEGER,t REAL);')
 c.execute('CREATE TABLE IF NOT EXISTS product_photos (product_id INTEGER PRIMARY KEY, jpeg BLOB NOT NULL)')
 if os.environ.get('DEMO')=='1' and os.environ.get('RENDER')!='true':
  c.execute('INSERT OR IGNORE INTO members VALUES(?,?,?,1)',('1001','テスト花店',generate_password_hash('1234')))
  c.execute('INSERT OR IGNORE INTO products(id,name,cost,price,stock) VALUES(1,"白菊",90,100,500)')
with db() as c:
 for table,cols in [('products',{'origin':'TEXT DEFAULT ""','spec':'TEXT DEFAULT ""','photo':'TEXT DEFAULT ""'}),('orders',{'delivery':'TEXT DEFAULT ""','batch':'TEXT DEFAULT ""','note':'TEXT DEFAULT ""'})]:
  existing={r['name'] for r in c.execute('PRAGMA table_info('+table+')')}
  for k,v in cols.items():
   if k not in existing:c.execute('ALTER TABLE '+table+' ADD COLUMN '+k+' '+v)
@app.before_request
def guard():
 if 'csrf' not in session: session['csrf']=secrets.token_hex(24)
 if request.method=='POST' and not hmac.compare_digest(session['csrf'],request.form.get('csrf','')): abort(403)
def token(): return '<input type="hidden" name="csrf" value="'+session['csrf']+'">'
def page(body,**kw):
 return render_template_string('''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>横浜磯子生花市場</title><style>body{font:18px sans-serif;background:#f2f6f1;color:#183b28;max-width:850px;margin:auto;padding:16px}section,form{background:white;padding:16px;margin:12px 0;border-radius:12px}input,select,button{font:inherit;padding:12px;margin:6px 0;max-width:100%;box-sizing:border-box}input,select{width:100%}button{background:#256344;color:white;border:0;border-radius:8px;width:100%}a{color:#256344}small{color:#52685a}</style><h2>横浜磯子生花市場</h2>'''+body,csrf=session['csrf'],**kw)
def login_form(): return page('''<form method="post" action="/login"><input type="hidden" name="csrf" value="{{csrf}}">会員番号<input name="id" required>暗証番号<input name="pin" type="password" inputmode="numeric" required><button>ログイン</button></form><a href="/admin">市場スタッフ</a>''')
@app.get('/')
def home():
 with db() as c:
  m=c.execute('SELECT * FROM members WHERE id=? AND active=1',(session.get('member',''),)).fetchone()
  if not m:return login_form()
  return page('''<p>{{m.name}} 様</p><a href="/history">注文履歴</a><form method="post" action="/basket"><input type="hidden" name="csrf" value="{{csrf}}">{% for p in products %}<section><h3>{{p.name}}</h3>{% if p.photo %}<img src="{{p.photo}}" alt="{{p.name}}" style="max-width:180px;max-height:150px">{% endif %}{{p.origin}} / {{p.spec}}<br>単価 {{p.price}}円 / 本・在庫 {{p.stock}}本<label>注文数量<input name="q_{{p.id}}" type="number" min="0" max="{{p.stock}}" value="0"></label></section>{% endfor %}<label>希望納品日<input type="date" name="delivery" required></label><select name="method"><option>市場引取</option><option>配達</option></select>備考<input name="note" maxlength="500"><button>注文内容を確認する</button></form><form method="post" action="/logout"><input type="hidden" name="csrf" value="{{csrf}}"><button>ログアウト</button></form>''',m=m,products=c.execute('SELECT * FROM products').fetchall())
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
  if not items:abort(400)
  session['order_token'] = secrets.token_hex(16)
  return page('''<h3>注文確認</h3><form method="post" action="/confirm"><input type="hidden" name="csrf" value="{{csrf}}"><input type="hidden" name="order_token" value="{{order_token}}">{% for p,q in items %}<section>{{p.name}} × {{q}}本 / {{p.price*q}}円<input type="hidden" name="q_{{p.id}}" value="{{q}}"><input type="hidden" name="price_{{p.id}}" value="{{p.price}}"></section>{% endfor %}<p>合計 {{total}}円</p><p>{{delivery}} / {{method}} / {{note}}</p><input type="hidden" name="delivery" value="{{delivery}}"><input type="hidden" name="method" value="{{method}}"><input type="hidden" name="note" value="{{note}}"><button>注文を確定する</button></form><a href="/">商品一覧へ戻る</a>''',items=items,order_token=session['order_token'],total=sum(p['price']*q for p,q in items),delivery=request.form.get('delivery',''),method=request.form.get('method',''),note=request.form.get('note',''))
@app.post('/confirm')
def confirm():
 from datetime import date,datetime
 from zoneinfo import ZoneInfo
 try:
  delivery=date.fromisoformat(request.form['delivery'])
  if delivery<datetime.now(ZoneInfo('Asia/Tokyo')).date() or delivery.weekday() not in (0,2,4):return '納品日は月・水・金から選択してください',400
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
  for p,q in items:
   c.execute('UPDATE products SET stock=stock-? WHERE id=?',(q,p['id']))
   c.execute('INSERT INTO orders(member,product,qty,price,cost,method,delivery,batch,note) VALUES(?,?,?,?,?,?,?,?,?)',(m['id'],p['name'],q,p['price'],p['cost'],method,delivery.isoformat(),batch,note))
 return redirect('/admin' if session.get('admin') else '/history')

def limited(c,key):
 r=c.execute('SELECT * FROM attempts WHERE key=?',(key,)).fetchone(); now=time.time()
 if r and now-r['t']<900 and r['n']>=5:return True
 c.execute('INSERT OR REPLACE INTO attempts VALUES(?,?,?)',(key,r['n']+1 if r and now-r['t']<900 else 1,r['t'] if r and now-r['t']<900 else now));return False
@app.post('/login')
def login():
 with db() as c:
  c.execute('BEGIN IMMEDIATE')
  key='member:'+request.form['id']
  if limited(c,key):return '15分後に再試行してください',429
  m=c.execute('SELECT * FROM members WHERE id=? AND active=1',(request.form['id'],)).fetchone()
  if not m or not check_password_hash(m['pin'],request.form['pin']):return 'ログイン情報を確認してください',401
  c.execute('DELETE FROM attempts WHERE key=?',(key,));session.clear();session['member']=m['id']
 return redirect('/')
@app.post('/logout')
def logout():session.clear();return redirect('/')
@app.get('/history')
def history():
 with db() as c:
  if not c.execute('SELECT 1 FROM members WHERE id=? AND active=1',(session.get('member',''),)).fetchone():abort(403)
  return page('<a href="/">商品一覧</a>{% for o in orders %}<section>{{o.product}} × {{o.qty}}本<br>{{o.price*o.qty}}円 / {{o.status}}<br>納品日 {{o.delivery}} / {{o.method}}<br>受付番号 {{o.batch}}</section>{% endfor %}',orders=c.execute('SELECT * FROM orders WHERE member=? ORDER BY id DESC',(session['member'],)).fetchall())
@app.route('/admin',methods=['GET','POST'])
def admin():
 if request.method=='POST':
  with db() as c:
   c.execute('BEGIN IMMEDIATE')
   if limited(c,'admin'):return '15分後に再試行してください',429
   pw=os.environ.get('ADMIN_PASSWORD')
   if not pw or not hmac.compare_digest(pw.encode(),request.form.get('password','').encode()):return 'ログイン情報を確認してください',403
   c.execute('DELETE FROM attempts WHERE key="admin"');session.clear();session['admin']=True
  return redirect('/admin')
 if not session.get('admin'):return page('<form method="post"><input type="hidden" name="csrf" value="{{csrf}}">管理者パスワード<input type="password" name="password" required><button>管理画面を開く</button></form>')
 with db() as c:
  return page('''<h3>市場管理</h3><p><a href="/phone">電話注文入力</a> ｜ <a href="/packing">納品日別仕分け</a></p><form method="post" action="/logout"><input type="hidden" name="csrf" value="{{csrf}}"><button>ログアウト</button></form><section>受注額 {{sales}}円 / 商品粗利益 {{gross}}円</section><h3>注文一覧</h3>{% for o in orders %}<form method="post" action="/status"><input type="hidden" name="csrf" value="{{csrf}}"><input type="hidden" name="id" value="{{o.id}}">{{o.member}} / {{o.product}} {{o.qty}}本 / {{o.method}} / {{o.status}} / 納品日 {{o.delivery}} / 受付番号 {{o.batch}} / 備考 {{o.note}}{% if o.status != '完了' %}<button>次の処理へ</button>{% endif %}</form>{% endfor %}<h3>商品登録・変更</h3>{% for p in products+[none] %}<form method="post" action="/product" enctype="multipart/form-data"><input type="hidden" name="csrf" value="{{csrf}}"><input type="hidden" name="id" value="{{p.id if p else ''}}">商品名<input name="name" required value="{{p.name if p else ''}}">産地<input name="origin" value="{{p.origin if p else ''}}">規格<input name="spec" value="{{p.spec if p else ''}}">{% if p and p.photo %}<img src="{{p.photo}}" alt="{{p.name}}" style="max-width:160px;max-height:120px;display:block">{% endif %}<label>商品写真（20 MBまで）<input type="file" name="photo_file" accept="image/jpeg,image/png,image/webp,image/heic,image/heif,.heic,.heif"></label>原価<input name="cost" type="number" min="0" required value="{{p.cost if p else 0}}">販売単価<input name="price" type="number" min="0" required value="{{p.price if p else 0}}">在庫<input name="stock" type="number" min="0" required value="{{p.stock if p else 0}}"><button>保存</button></form>{% endfor %}<h3>会員登録</h3><form method="post" action="/member"><input type="hidden" name="csrf" value="{{csrf}}">会員番号<input name="id" required>店舗名<input name="name" required>暗証番号<input name="pin" pattern="[0-9]{4}" required><button>登録</button></form>''',orders=c.execute('SELECT * FROM orders ORDER BY id DESC').fetchall(),products=c.execute('SELECT * FROM products').fetchall(),sales=c.execute('SELECT coalesce(sum(qty*price),0) FROM orders').fetchone()[0],gross=c.execute('SELECT coalesce(sum(qty*(price-cost)),0) FROM orders').fetchone()[0])
@app.post('/status')
def status():
 if not session.get('admin'):abort(403)
 with db() as c:c.execute("UPDATE orders SET status=CASE status WHEN '未確認' THEN '受付済' WHEN '受付済' THEN '仕分け済' ELSE '完了' END WHERE id=?",(request.form['id'],))
 return redirect('/admin')
@app.errorhandler(413)
def photo_too_large(error):
 return page('<p>写真は20 MB以下にしてください。</p><a href="/admin">管理画面へ戻る</a>'), 413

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

@app.post('/product')
def product():
 if not session.get('admin'):abort(403)
 try:nums=[int(request.form[k]) for k in ('cost','price','stock')]
 except ValueError:abort(400)
 if min(nums)<0 or not request.form['name'].strip():abort(400)
 upload = request.files.get('photo_file')
 jpeg = None
 if upload and upload.filename:
  try:
   jpeg = encode_product_photo(upload)
  except (OSError, ValueError, SyntaxError, RuntimeError, Image.DecompressionBombError):
   return page('<p>写真を読み込めませんでした。JPEG・PNG・WebP・HEICの写真を選び直してください。</p><a href="/admin">管理画面へ戻る</a>'), 400
 with db() as c:
  vals=(request.form['name'],*nums,request.form.get('origin',''),request.form.get('spec',''))
  product_id = request.form['id']
  if product_id:
   updated = c.execute('UPDATE products SET name=?,cost=?,price=?,stock=?,origin=?,spec=? WHERE id=?', (*vals, product_id))
   if not updated.rowcount:
    abort(404)
  else:
   product_id = c.execute('INSERT INTO products(name,cost,price,stock,origin,spec) VALUES(?,?,?,?,?,?)', vals).lastrowid
  if jpeg is not None:
   c.execute('INSERT OR REPLACE INTO product_photos (product_id,jpeg) VALUES (?,?)', (product_id,jpeg))
   c.execute('UPDATE products SET photo=? WHERE id=?', (f'/product-photo/{product_id}',product_id))
 return redirect('/admin')
@app.post('/member')
def member():
 if not session.get('admin'):abort(403)
 pin=request.form['pin'];
 if len(pin)!=4 or not pin.isascii() or not pin.isdigit():abort(400)
 try:
  with db() as c:c.execute('INSERT INTO members VALUES(?,?,?,1)',(request.form['id'],request.form['name'],generate_password_hash(pin)))
 except sqlite3.IntegrityError:return '会員番号が重複しています',409
 return redirect('/admin')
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
if __name__=='__main__':app.run(host='127.0.0.1',port=5000)
