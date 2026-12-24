import os, sqlite3, uuid, hashlib, secrets, subprocess, threading, time
from datetime import datetime
from functools import wraps
from flask import Flask, render_template, request, redirect, url_for, session, flash, send_from_directory, abort
from werkzeug.utils import secure_filename

APP_DIR = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(APP_DIR, 'ip_orders.db')
UPLOAD_DIR = os.path.join(APP_DIR, 'uploads')
os.makedirs(UPLOAD_DIR, exist_ok=True)
app = Flask(__name__)
app.secret_key = os.environ.get('IP_SECRET_KEY', 'LOCAL-ONLY-CHANGE-THIS-SECRET-KEY')
app.config['MAX_CONTENT_LENGTH'] = 25 * 1024 * 1024
ALLOWED = {'pdf', 'jpg', 'jpeg', 'png'}
# Four editable price entries across the three customer-facing service categories.
RATES = {'BW Printout': 5, 'Colour Printout': 10, 'Photo / ID Scan - BW': 5, 'Photo / ID Scan - Colour': 10}
RETENTION_SECONDS = 30 * 60


def db():
    con = sqlite3.connect(DB, timeout=20)
    con.row_factory = sqlite3.Row
    return con


def generate_password_hash(password):
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac('sha256', password.encode(), salt.encode(), 180000).hex()
    return f'{salt}${digest}'


def check_password(password, stored):
    try:
        salt, digest = stored.split('$', 1)
        return secrets.compare_digest(hashlib.pbkdf2_hmac('sha256', password.encode(), salt.encode(), 180000).hex(), digest)
    except Exception:
        return False


def cleanup_expired_orders():
    """Delete each order independently as soon as its own 30-minute age expires."""
    cutoff = time.time() - RETENTION_SECONDS
    try:
        with db() as con:
            # created_ts is stored per order; legacy rows are assigned their parsed creation time on migration.
            rows = con.execute('SELECT id, filename FROM orders WHERE created_ts IS NOT NULL AND created_ts <= ?', (cutoff,)).fetchall()
            if rows:
                con.executemany('DELETE FROM orders WHERE id=?', [(r['id'],) for r in rows])
        for row in rows:
            if row['filename']:
                try: os.remove(os.path.join(UPLOAD_DIR, row['filename']))
                except FileNotFoundError: pass
                except OSError: app.logger.exception('Could not delete expired upload')
    except sqlite3.Error:
        app.logger.exception('Order cleanup failed')


def cleanup_loop():
    while True:
        cleanup_expired_orders()
        time.sleep(5)


def init_db():
    with db() as con:
        con.execute('''CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT, code TEXT UNIQUE, customer TEXT, phone TEXT,
            service TEXT, sides TEXT, pages INTEGER, copies INTEGER, filename TEXT, amount REAL,
            payment TEXT, status TEXT, created TEXT, note TEXT DEFAULT '', created_ts REAL)''')
        cols = {r['name'] for r in con.execute('PRAGMA table_info(orders)')}
        if 'created_ts' not in cols:
            con.execute('ALTER TABLE orders ADD COLUMN created_ts REAL')
            # Existing starter rows get a conservative migration timestamp (now), not immediate deletion.
            con.execute('UPDATE orders SET created_ts=? WHERE created_ts IS NULL', (time.time(),))
        con.execute('''CREATE TABLE IF NOT EXISTS admins (username TEXT PRIMARY KEY, password_hash TEXT NOT NULL)''')
        con.execute('''CREATE TABLE IF NOT EXISTS rates (service TEXT PRIMARY KEY, price REAL NOT NULL)''')
        # Remove legacy service prices and seed the requested current prices.
        for old in ('BW Xerox', 'Colour Xerox', 'Document Printing', 'Photo / ID Card'):
            con.execute('DELETE FROM rates WHERE service=?', (old,))
        for service, price in RATES.items():
            con.execute('INSERT OR IGNORE INTO rates(service,price) VALUES(?,?)', (service, price))
        if con.execute('SELECT COUNT(*) FROM admins').fetchone()[0] == 0:
            # On Render, set these generated secrets in the service environment.
            accounts = [
                ('pijush', os.environ.get('ADMIN_PASSWORD_PIJUSH', 'ChangeMe123!')),
                ('siddhartha', os.environ.get('ADMIN_PASSWORD_SIDDHARTHA', 'ChangeMe123!')),
            ]
            for username, password in accounts:
                con.execute('INSERT INTO admins VALUES(?,?)', (username, generate_password_hash(password)))


def admin_required(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        if not session.get('admin'): return redirect(url_for('login'))
        return fn(*args, **kwargs)
    return wrapped


def try_auto_crop(path):
    """Best-effort document-edge crop for uploaded raster images; PDF files are left unchanged."""
    try:
        import cv2
        import numpy as np
        image = cv2.imread(path)
        if image is None: return False
        h, w = image.shape[:2]
        if min(h, w) < 250: return False
        scale = min(1.0, 1200.0 / max(h, w))
        work = cv2.resize(image, (int(w*scale), int(h*scale))) if scale < 1 else image.copy()
        gray = cv2.cvtColor(work, cv2.COLOR_BGR2GRAY)
        blur = cv2.GaussianBlur(gray, (5,5), 0)
        edges = cv2.Canny(blur, 50, 150)
        contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        contours = sorted(contours, key=cv2.contourArea, reverse=True)[:15]
        for contour in contours:
            peri = cv2.arcLength(contour, True)
            approx = cv2.approxPolyDP(contour, 0.02 * peri, True)
            if len(approx) == 4 and cv2.contourArea(approx) > (work.shape[0]*work.shape[1]*0.12):
                pts = approx.reshape(4,2).astype('float32')
                s = pts.sum(axis=1); d = np.diff(pts, axis=1).reshape(-1)
                rect = np.array([pts[np.argmin(s)], pts[np.argmin(d)], pts[np.argmax(s)], pts[np.argmax(d)]], dtype='float32')
                (tl,tr,br,bl) = rect
                width = int(max(np.linalg.norm(br-bl), np.linalg.norm(tr-tl)))
                height = int(max(np.linalg.norm(tr-br), np.linalg.norm(tl-bl)))
                if width < 80 or height < 80: continue
                dest = np.array([[0,0],[width-1,0],[width-1,height-1],[0,height-1]], dtype='float32')
                matrix = cv2.getPerspectiveTransform(rect, dest)
                cropped = cv2.warpPerspective(work, matrix, (width,height))
                cv2.imwrite(path, cropped)
                return True
    except Exception:
        app.logger.exception('Auto-crop unavailable or failed; original upload retained')
    return False


@app.route('/health')
def health():
    return {'status': 'ok'}, 200


@app.before_request
def expire_orders_before_request():
    cleanup_expired_orders()


@app.route('/')
def home():
    with db() as con:
        rates = {r['service']: r['price'] for r in con.execute('SELECT * FROM rates')}
    return render_template('home.html', rates=rates)


@app.route('/order', methods=['POST'])
def order():
    customer = request.form.get('customer', '').strip()
    phone = request.form.get('phone', '').strip()
    category = request.form.get('service', '')
    photo_mode = request.form.get('photo_mode', 'BW')
    pages = max(1, min(500, int(request.form.get('pages', 1) or 1)))
    copies = max(1, min(100, int(request.form.get('copies', 1) or 1)))
    sides = request.form.get('sides', 'Single-sided')
    payment = request.form.get('payment', 'Cash at shop')
    f = request.files.get('document')
    if category == 'Photo / ID Scan':
        service = 'Photo / ID Scan - Colour' if photo_mode == 'Colour' else 'Photo / ID Scan - BW'
    else:
        service = category
    if not customer or not phone or service not in RATES or not f or not f.filename:
        flash('Please complete all fields and attach a file.')
        return redirect(url_for('home'))
    ext = f.filename.rsplit('.', 1)[-1].lower() if '.' in f.filename else ''
    if ext not in ALLOWED:
        flash('Only PDF, JPG, JPEG and PNG files are accepted.')
        return redirect(url_for('home'))
    with db() as con:
        row = con.execute('SELECT price FROM rates WHERE service=?', (service,)).fetchone()
    rate = float(row['price']) if row else RATES[service]
    amount = rate * pages * copies
    stored = f'{uuid.uuid4().hex}_{secure_filename(f.filename)}'
    path = os.path.join(UPLOAD_DIR, stored)
    f.save(path)
    cropped = try_auto_crop(path) if category == 'Photo / ID Scan' and ext in {'jpg','jpeg','png'} else False
    code = 'IP' + uuid.uuid4().hex[:8].upper()
    status = 'Awaiting owner confirmation' if payment == 'Cash at shop' else 'Payment verification required'
    now = time.time()
    with db() as con:
        con.execute('''INSERT INTO orders(code,customer,phone,service,sides,pages,copies,filename,amount,payment,status,created,created_ts,note)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)''', (code,customer,phone,service,sides,pages,copies,stored,amount,payment,status,datetime.now().strftime('%d-%m-%Y %I:%M %p'),now,'Auto-crop applied' if cropped else ('Auto-crop not detected; original retained' if category == 'Photo / ID Scan' else '')))
    return render_template('submitted.html', code=code, amount=amount, payment=payment, cropped=cropped)


@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form.get('username', '').strip().lower()
        password = request.form.get('password', '')
        with db() as con: row = con.execute('SELECT * FROM admins WHERE username=?', (username,)).fetchone()
        if row and check_password(password, row['password_hash']):
            session['admin'] = username
            return redirect(url_for('admin'))
        flash('Incorrect username or password.')
    return render_template('login.html')


@app.route('/logout')
def logout():
    session.clear(); return redirect(url_for('home'))


@app.route('/admin')
@admin_required
def admin():
    with db() as con:
        orders = con.execute('SELECT * FROM orders ORDER BY id DESC').fetchall()
        rates = con.execute('SELECT * FROM rates ORDER BY service').fetchall()
    return render_template('admin.html', orders=orders, rates=rates, username=session['admin'])


@app.route('/admin/order/<int:oid>/<action>', methods=['POST'])
@admin_required
def order_action(oid, action):
    allowed = {'cash_received': ('Cash received — ready to print', 'Cash at shop'), 'payment_verified': ('Online payment verified — ready to print', 'Online UPI'), 'cancel': ('Cancelled', None)}
    if action not in allowed: abort(400)
    status, _ = allowed[action]
    with db() as con:
        row = con.execute('SELECT * FROM orders WHERE id=?', (oid,)).fetchone()
        if not row: abort(404)
        if action == 'cash_received' and row['payment'] != 'Cash at shop': abort(400)
        if action == 'payment_verified' and row['payment'] != 'Online UPI': abort(400)
        con.execute('UPDATE orders SET status=? WHERE id=?', (status, oid))
    flash('Order status updated. Print is still a separate owner action.')
    return redirect(url_for('admin'))


@app.route('/admin/print/<int:oid>', methods=['POST'])
@admin_required
def print_order(oid):
    with db() as con: row = con.execute('SELECT * FROM orders WHERE id=?', (oid,)).fetchone()
    if not row: abort(404)
    if 'ready to print' not in row['status'].lower():
        flash('Confirm payment/cash first.'); return redirect(url_for('admin'))
    path = os.path.join(UPLOAD_DIR, row['filename'])
    if not os.path.isfile(path): flash('Uploaded file is missing.'); return redirect(url_for('admin'))
    try:
        if os.name == 'nt': os.startfile(path, 'print')
        else: subprocess.Popen(['lp', path])
        with db() as con: con.execute("UPDATE orders SET status='Sent to Windows default printer' WHERE id=?", (oid,))
        flash('Print command sent to the default printer. Check the printer queue.')
    except Exception as e: flash('Could not send print command: ' + str(e))
    return redirect(url_for('admin'))


@app.route('/admin/rates', methods=['POST'])
@admin_required
def save_rates():
    with db() as con:
        for service in RATES:
            try:
                price = max(0, float(request.form.get(service, RATES[service])))
                con.execute('UPDATE rates SET price=? WHERE service=?', (price, service))
            except (ValueError, TypeError): pass
    flash('Prices updated.'); return redirect(url_for('admin'))


@app.route('/admin/file/<int:oid>')
@admin_required
def admin_file(oid):
    with db() as con: row = con.execute('SELECT filename FROM orders WHERE id=?', (oid,)).fetchone()
    if not row: abort(404)
    return send_from_directory(UPLOAD_DIR, row['filename'], as_attachment=True)


@app.errorhandler(413)
def too_large(_): return 'File is too large. Maximum upload size is 25 MB.', 413


# Gunicorn imports app:app, so initialize the database and per-order expiry worker
# when the WSGI module loads. Render is configured for one worker to avoid duplicate cleaners.
init_db()
threading.Thread(target=cleanup_loop, daemon=True, name='order-expiry-cleaner').start()

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=int(os.environ.get('PORT', 5000)), debug=False)
