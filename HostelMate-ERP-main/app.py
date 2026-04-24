from flask import Flask, render_template, request, redirect, url_for, session, flash, Response
import sqlite3
from werkzeug.security import generate_password_hash, check_password_hash
import datetime
import os
import time
import uuid
import csv
import random
import json
import razorpay
import hmac
import hashlib
from io import StringIO
from werkzeug.utils import secure_filename
from functools import wraps

app = Flask(__name__)
app.secret_key = "hostel_mate_local_2026"

# --- CONFIGURATION ---
UPLOAD_FOLDER = 'static/uploads'
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg'}

if not os.path.exists(UPLOAD_FOLDER):
    os.makedirs(UPLOAD_FOLDER)

# --- PAYMENT GATEWAY CONFIG ---
RAZORPAY_KEY_ID = 'rzp_test_YOUR_KEY_HERE'
RAZORPAY_KEY_SECRET = 'YOUR_SECRET_HERE'
razorpay_client = razorpay.Client(auth=(RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET))

# --- HELPER FUNCTIONS ---
def get_db():
    conn = sqlite3.connect('hostel_system.db')
    conn.row_factory = sqlite3.Row
    return conn

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

# --- SECURITY DECORATORS ---
def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'username' not in session or 'session_token' not in session:
            flash("Please log in to access this page.", "warning")
            return redirect(url_for('signin'))
            
        conn = get_db()
        user = conn.execute("SELECT session_token FROM users WHERE id=?", (session['user_id'],)).fetchone()
        conn.close()
        
        if not user or user['session_token'] != session['session_token']:
            session.clear()
            flash("Logged out: Your account was accessed from another device.", "danger")
            return redirect(url_for('signin'))
            
        return f(*args, **kwargs)
    return decorated_function

def role_required(*roles):
    def decorator(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            if 'role' not in session or session.get('role') not in roles:
                flash("Unauthorized access. Privileges required.", "danger")
                return redirect(url_for('dashboard'))
            return f(*args, **kwargs)
        return decorated_function
    return decorator

# --- DATABASE SETUP ---
def create_tables():
    conn = get_db()
    try:
        conn.execute('''CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT UNIQUE NOT NULL, full_name TEXT,
            password TEXT, role TEXT NOT NULL, mobile TEXT, address TEXT,              
            parent_name TEXT, parent_phone TEXT, is_verified INTEGER DEFAULT 0, 
            room_id INTEGER, balance REAL DEFAULT 0.0, profile_pic TEXT DEFAULT 'default.png',
            FOREIGN KEY(room_id) REFERENCES rooms(id))''')
        
        conn.execute('''CREATE TABLE IF NOT EXISTS rooms (
            id INTEGER PRIMARY KEY AUTOINCREMENT, room_number TEXT UNIQUE NOT NULL, capacity INTEGER NOT NULL)''')
        
        if not conn.execute("SELECT * FROM users WHERE role = 'Admin'").fetchone():
            conn.execute("INSERT INTO users (username, full_name, password, role, is_verified) VALUES (?, ?, ?, 'Admin', 1)", 
                         ('admin@hostel.com', 'Chief Warden', generate_password_hash('admin#123')))
        
        if not conn.execute("SELECT * FROM users WHERE role = 'Security'").fetchone():
            conn.execute("INSERT INTO users (username, full_name, password, role, is_verified) VALUES (?, ?, ?, 'Security', 1)", 
                         ('guard@hostel.com', 'Head Security', generate_password_hash('guard123')))
        
        if not conn.execute("SELECT * FROM users WHERE role = 'Cook'").fetchone():
            conn.execute("INSERT INTO users (username, full_name, password, role, is_verified) VALUES (?, ?, ?, 'Cook', 1)", 
                         ('cook@hostel.com', 'Mess Manager', generate_password_hash('cook123')))

        conn.execute('CREATE TABLE IF NOT EXISTS notices (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, message TEXT NOT NULL, date_posted DATE DEFAULT CURRENT_DATE)')
        conn.execute('CREATE TABLE IF NOT EXISTS complaints (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, issue TEXT NOT NULL, status TEXT DEFAULT "Pending", date_filed DATE DEFAULT CURRENT_DATE)')
        conn.execute('CREATE TABLE IF NOT EXISTS leave_requests (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, start_date TEXT, end_date TEXT, reason TEXT, status TEXT DEFAULT "Pending")')
        conn.execute('CREATE TABLE IF NOT EXISTS mess_menu (day TEXT PRIMARY KEY, breakfast TEXT, lunch TEXT, dinner TEXT)')
        conn.execute('CREATE TABLE IF NOT EXISTS dues (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, amount REAL NOT NULL, reason TEXT NOT NULL, date_added DATE DEFAULT CURRENT_DATE, status TEXT DEFAULT "Pending", FOREIGN KEY(user_id) REFERENCES users(id))')
        conn.execute('CREATE TABLE IF NOT EXISTS attendance (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, date TEXT NOT NULL, status TEXT NOT NULL, FOREIGN KEY(user_id) REFERENCES users(id))')
        
        conn.execute('''CREATE TABLE IF NOT EXISTS visitors (
            id INTEGER PRIMARY KEY AUTOINCREMENT, student_id INTEGER, visitor_name TEXT NOT NULL, 
            relation TEXT NOT NULL, check_in DATETIME DEFAULT CURRENT_TIMESTAMP, check_out DATETIME, 
            FOREIGN KEY(student_id) REFERENCES users(id))''')
        
        conn.execute('CREATE TABLE IF NOT EXISTS laundry_logs (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, cloth_count INTEGER NOT NULL, status TEXT DEFAULT "Washing", date_given DATE DEFAULT CURRENT_DATE, FOREIGN KEY(user_id) REFERENCES users(id))')
        conn.execute('CREATE TABLE IF NOT EXISTS cleaning (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, room_number TEXT, request_date DATE, status TEXT DEFAULT "Pending", FOREIGN KEY(user_id) REFERENCES users(id))')
        conn.execute('CREATE TABLE IF NOT EXISTS gate_logs (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, out_time DATETIME DEFAULT CURRENT_TIMESTAMP, in_time DATETIME, reason TEXT, status TEXT DEFAULT "OUT", FOREIGN KEY(user_id) REFERENCES users(id))')
        conn.execute('CREATE TABLE IF NOT EXISTS vehicles (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, vehicle_type TEXT, plate_number TEXT, status TEXT DEFAULT "Registered", FOREIGN KEY(user_id) REFERENCES users(id))')

        if conn.execute("SELECT COUNT(*) FROM mess_menu").fetchone()[0] == 0:
            for d in ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']:
                conn.execute("INSERT INTO mess_menu VALUES (?, 'Not Set', 'Not Set', 'Not Set')", (d,))
        
        try:
            conn.execute("ALTER TABLE users ADD COLUMN session_token TEXT")
        except sqlite3.OperationalError:
            pass      
        conn.commit()
    finally:
        conn.close()

# --- AUTH ROUTES ---
@app.route('/')
def index():
    if 'username' in session: 
        role = session.get('role')
        if role == 'Security': return redirect(url_for('security_dashboard'))
        if role == 'Cook': return redirect(url_for('mess_dashboard'))
        return redirect(url_for('dashboard'))
    return render_template('landing.html')

@app.route('/signin')
def signin():
    if 'username' in session: return redirect(url_for('dashboard'))
    return render_template('login.html')

@app.route('/login', methods=['POST'])
def login():
    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE username = ?", (request.form['username'],)).fetchone()
    conn.close()
    
    if user:
        if user['role'] in ['Clerk', 'Cleaner', 'Worker']:
            flash("This account is for administrative records only and does not have portal access.", "info")
            return redirect(url_for('signin'))

        if user['is_verified'] == 0:
            flash("Account needs setup. Please verify your email.", "warning")
            return redirect(url_for('setup'))
        
        if check_password_hash(user['password'], request.form['password']):
            new_token = uuid.uuid4().hex
            
            conn = get_db()
            conn.execute("UPDATE users SET session_token = ? WHERE id = ?", (new_token, user['id']))
            conn.commit()
            conn.close()
            
            session.update({
                'user_id': user['id'], 
                'username': user['username'], 
                'role': user['role'],
                'full_name': user['full_name'],    
                'profile_pic': user['profile_pic'], 
                'session_token': new_token
            })
            
            if user['role'] == 'Security': return redirect(url_for('security_dashboard'))
            if user['role'] == 'Cook': return redirect(url_for('mess_dashboard'))
            return redirect(url_for('dashboard'))
            
    flash("Invalid credentials.", "danger")
    return redirect(url_for('signin'))

@app.route('/logout')
def logout():
    session.clear()
    flash("You have been successfully logged out.", "success")
    return redirect(url_for('signin'))

@app.route('/export_students')
@login_required
@role_required('Admin')
def export_students():
    conn = get_db()
    students = conn.execute("""
        SELECT u.id, u.full_name, u.username, u.mobile, r.room_number, u.balance 
        FROM users u 
        LEFT JOIN rooms r ON u.room_id = r.id 
        WHERE u.role='Student'
    """).fetchall()
    conn.close()

    output = StringIO()
    writer = csv.writer(output)
    writer.writerow(['Student ID', 'Full Name', 'Email', 'Mobile', 'Room Number', 'Pending Dues (Rs)'])
    for s in students:
        writer.writerow([s['id'], s['full_name'], s['username'], s['mobile'], s['room_number'], s['balance']])
        
    return Response(output.getvalue(), mimetype="text/csv", headers={"Content-Disposition": "attachment;filename=Student_Report.csv"})

# --- OTP SETUP FLOW (SECURED) ---
@app.route('/setup', methods=['GET', 'POST'])
def setup():
    if request.method == 'POST':
        email = request.form['email']
        conn = get_db()
        user = conn.execute("SELECT * FROM users WHERE username = ?", (email,)).fetchone()
        conn.close()
        
        if user:
            if user['is_verified'] == 1:
                flash("This account is already active. Please login.", "info")
                return redirect(url_for('signin'))
                
            session['setup_email'] = email
            session['otp'] = str(random.randint(1000, 9999)) 
            return redirect(url_for('setup_otp'))
            
        flash("Email not found in system.", "danger")
    return render_template('setup_start.html')

@app.route('/setup_otp')
def setup_otp():
    if 'setup_email' not in session: return redirect(url_for('setup'))
    return render_template('setup_otp.html')

@app.route('/verify_otp', methods=['POST'])
def verify_otp():
    if request.form['otp'] == session.get('otp'):
        session['otp_verified'] = True  # SECURED
        return render_template('setup_password.html')
    flash("Invalid OTP.", "danger")
    return redirect(url_for('setup_otp'))

@app.route('/finalize', methods=['POST'])
def finalize():
    if not session.get('otp_verified'): # SECURED
        flash("Security error: You must verify your OTP first.", "danger")
        return redirect(url_for('setup'))
        
    email = session.get('setup_email')
    password = request.form['password']
    if email:
        conn = get_db()
        conn.execute("UPDATE users SET password=?, is_verified=1 WHERE username=?", 
                     (generate_password_hash(password), email))
        conn.commit()
        conn.close()
        session.clear()
        flash("Setup Complete! You can now login.", "success")
        return redirect(url_for('signin'))
    return redirect(url_for('setup'))

# --- PROFILE ROUTES ---
@app.route('/upload_profile_pic', methods=['POST'])
@login_required
def upload_profile_pic():
    if 'file' not in request.files: return redirect(url_for('dashboard'))
    file = request.files['file']
    if file.filename == '': return redirect(url_for('dashboard'))
    if file and allowed_file(file.filename):
        filename = secure_filename(f"user_{session['user_id']}_{file.filename}")
        file.save(os.path.join(app.config['UPLOAD_FOLDER'], filename))
        conn = get_db()
        conn.execute("UPDATE users SET profile_pic=? WHERE id=?", (filename, session['user_id']))
        conn.commit()
        conn.close()
        flash("Profile picture updated!", "success")
    return redirect(url_for('dashboard'))

@app.route('/update_profile', methods=['POST'])
@login_required
@role_required('Student')
def update_profile():
    conn = get_db()
    try:
        mobile = request.form.get('mobile', '')
        address = request.form.get('address', '')
        parent_name = request.form.get('parent_name', '')
        parent_phone = request.form.get('parent_phone', '')
        
        conn.execute("UPDATE users SET mobile=?, address=?, parent_name=?, parent_phone=? WHERE id=?", 
                     (mobile, address, parent_name, parent_phone, session['user_id']))
        
        if 'profile_pic' in request.files:
            file = request.files['profile_pic']
            if file and file.filename != '' and allowed_file(file.filename):
                filename = secure_filename(f"user_{session['user_id']}_{file.filename}")
                file.save(os.path.join(app.config['UPLOAD_FOLDER'], filename))
                conn.execute("UPDATE users SET profile_pic=? WHERE id=?", (filename, session['user_id']))
                session['profile_pic'] = filename
                
        conn.commit()
        flash("Profile Updated Successfully", "success")
    except Exception as e:
        flash("Failed to update profile. Please check your inputs.", "danger")
    finally:
        conn.close()
    return redirect(url_for('student_life'))

# --- DASHBOARD ROUTES ---
@app.route('/dashboard')
@login_required
def dashboard():
    conn = get_db()
    today_str = datetime.date.today().isoformat()

    if session['role'] == 'Admin':
        active_visitors = conn.execute("SELECT v.*, u.full_name FROM visitors v LEFT JOIN users u ON v.student_id=u.id WHERE v.check_out IS NULL").fetchall()
        all_students = conn.execute("SELECT u.*, r.room_number FROM users u LEFT JOIN rooms r ON u.room_id=r.id WHERE u.role='Student'").fetchall()
        
        stats = {
            'total_students': conn.execute("SELECT COUNT(*) FROM users WHERE role='Student'").fetchone()[0],
            'present_today': conn.execute("SELECT COUNT(*) FROM attendance WHERE date=? AND status='Present'", (today_str,)).fetchone()[0]
        }
        
        pending_laundry = conn.execute("SELECT l.*, u.full_name, r.room_number FROM laundry_logs l JOIN users u ON l.user_id=u.id LEFT JOIN rooms r ON u.room_id=r.id WHERE l.status='Washing'").fetchall()
        cleaning_reqs = conn.execute("SELECT c.*, u.full_name, r.room_number FROM cleaning c JOIN users u ON c.user_id=u.id LEFT JOIN rooms r ON u.room_id=r.id WHERE c.status='Pending'").fetchall()
        vehicles = conn.execute("SELECT v.*, u.full_name, r.room_number FROM vehicles v JOIN users u ON v.user_id=u.id LEFT JOIN rooms r ON u.room_id=r.id").fetchall()
        all_dues = conn.execute("SELECT d.*, u.full_name, r.room_number FROM dues d JOIN users u ON d.user_id=u.id LEFT JOIN rooms r ON u.room_id=r.id WHERE d.status='Pending' ORDER BY d.id DESC").fetchall()

        data = {'today_date': today_str, 'active_visitors': active_visitors, 'all_students': all_students, 'stats': stats, 'pending_laundry': pending_laundry, 'cleaning_reqs': cleaning_reqs, 'vehicles': vehicles, 'all_dues': all_dues}
        conn.close()
        return render_template('admin_dashboard.html', **data)
    
    elif session['role'] == 'Student':
        user = conn.execute("SELECT * FROM users WHERE id=?", (session['user_id'],)).fetchone()
        today_attendance = conn.execute("SELECT status FROM attendance WHERE user_id=? AND date=?", (user['id'], today_str)).fetchone()
        my_dues = conn.execute("SELECT * FROM dues WHERE user_id=? AND status='Pending'", (user['id'],)).fetchall()
        room_info = conn.execute("SELECT room_number FROM rooms WHERE id=?", (user['room_id'],)).fetchone() if user['room_id'] else None
        
        data = {
            'user': user,
            'room_number': room_info['room_number'] if room_info else 'Unassigned', 
            'today_attendance': today_attendance or {'status': 'Not Marked Yet'},
            'notices': conn.execute("SELECT * FROM notices ORDER BY id DESC LIMIT 5").fetchall(),
            'menu': conn.execute("SELECT * FROM mess_menu WHERE day=?", (datetime.datetime.now().strftime('%A'),)).fetchone(),
            'total_dues': sum(d['amount'] for d in my_dues) if my_dues else 0,
            'ts': int(time.time()),
            'day': datetime.datetime.now().strftime('%B %d')
        }
        conn.close()
        return render_template('student_dashboard.html', **data)
    
    return redirect(url_for('index'))

@app.route('/student_life')
@login_required
@role_required('Student')
def student_life():
    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE id=?", (session['user_id'],)).fetchone()
    my_dues = conn.execute("SELECT * FROM dues WHERE user_id=? AND status='Pending'", (user['id'],)).fetchall()
    
    roommates = []
    if user['room_id']:
        roommates = conn.execute("SELECT full_name FROM users WHERE room_id=? AND id!=?", (user['room_id'], user['id'])).fetchall()

    data = {
        'user': user, 'room': conn.execute("SELECT * FROM rooms WHERE id=?", (user['room_id'],)).fetchone(),
        'roommates': roommates, 'menu': conn.execute("SELECT * FROM mess_menu WHERE day=?", (datetime.datetime.now().strftime('%A'),)).fetchone(),
        'my_dues': my_dues, 'total_dues': sum(d['amount'] for d in my_dues) if my_dues else 0,
        'my_vehicles': conn.execute("SELECT * FROM vehicles WHERE user_id=?", (user['id'],)).fetchall(),
        'my_laundry': conn.execute("SELECT * FROM laundry_logs WHERE user_id=? ORDER BY id DESC LIMIT 1", (user['id'],)).fetchall()
    }
    conn.close()
    return render_template('student_life.html', **data)

@app.route('/student_actions')
@login_required
@role_required('Student')
def student_actions():
    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE id=?", (session['user_id'],)).fetchone()
    data = {'user': user, 'my_leaves': conn.execute("SELECT * FROM leave_requests WHERE user_id=? ORDER BY id DESC", (user['id'],)).fetchall(), 'my_complaints': conn.execute("SELECT * FROM complaints WHERE user_id=? ORDER BY id DESC", (user['id'],)).fetchall()}
    conn.close()
    return render_template('student_actions.html', **data)

# --- DUE PAYMENT ROUTES ---
@app.route('/pay_due/<int:due_id>', methods=['POST'])
@login_required
@role_required('Student')
def pay_due(due_id):
    conn = get_db()
    due = conn.execute("SELECT * FROM dues WHERE id=? AND user_id=? AND status='Pending'", 
                       (due_id, session['user_id'])).fetchone()
    conn.close()

    if not due:
        flash("Invalid due or already paid.", "danger")
        return redirect(url_for('student_life'))

    # Directly send them to our mock checkout page
    return render_template('checkout.html', amount=due['amount'], due_id=due_id)

@app.route('/process_mock_payment', methods=['POST'])
@login_required
@role_required('Student')
def process_mock_payment():
    due_id = request.form.get('due_id')
    
    conn = get_db()
    due = conn.execute("SELECT amount FROM dues WHERE id=?", (due_id,)).fetchone()
    
    if due:
        # Update the due status to Paid
        conn.execute("UPDATE dues SET status='Paid' WHERE id=?", (due_id,))
        # Deduct the balance from the user's account
        conn.execute("UPDATE users SET balance = balance - ? WHERE id=?", 
                     (due['amount'], session['user_id']))
        conn.commit()
        flash("Payment Successful! Receipt generated.", "success")
    else:
        flash("Payment processing failed.", "danger")
        
    conn.close()
    return redirect(url_for('student_life'))

# --- STUDENT FORM SUBMISSIONS ---
@app.route('/request_cleaning', methods=['POST'])
@login_required
@role_required('Student')
def request_cleaning():
    conn = get_db(); conn.execute("INSERT INTO cleaning (user_id, room_number, request_date) VALUES (?,?,?)", (session['user_id'], request.form['room'], request.form['date'])); conn.commit(); conn.close(); flash("Cleaning Requested", "success"); return redirect(url_for('student_actions'))

@app.route('/log_laundry', methods=['POST'])
@login_required
@role_required('Student')
def log_laundry():
    conn = get_db(); conn.execute("INSERT INTO laundry_logs (user_id, cloth_count) VALUES (?, ?)", (session['user_id'], request.form['cloth_count'])); conn.commit(); conn.close(); flash("Laundry Logged", "success"); return redirect(url_for('student_actions'))

@app.route('/register_vehicle', methods=['POST'])
@login_required
@role_required('Student')
def register_vehicle():
    conn = get_db(); conn.execute("INSERT INTO vehicles (user_id, vehicle_type, plate_number) VALUES (?,?,?)", (session['user_id'], request.form['type'], request.form['plate'])); conn.commit(); conn.close(); flash("Vehicle Registered", "success"); return redirect(url_for('student_actions'))

@app.route('/submit_form/<form_type>', methods=['POST'])
@login_required
@role_required('Student')
def submit_form(form_type):
    conn = get_db()
    try:
        if form_type == 'complaint': 
            conn.execute("INSERT INTO complaints (user_id, issue) VALUES (?,?)", 
                         (session['user_id'], request.form['issue']))
        elif form_type == 'leave': 
            conn.execute("INSERT INTO leave_requests (user_id, start_date, end_date, reason) VALUES (?,?,?,?)", 
                         (session['user_id'], request.form['start_date'], request.form['end_date'], request.form['reason']))
        conn.commit()
        flash("Request submitted successfully.", "success")
    except Exception as e:
        flash("Failed to submit request.", "danger")
    finally:
        conn.close()
    return redirect(url_for('student_actions'))

# --- ADMIN ROUTES ---
@app.route('/admissions')
@login_required
@role_required('Admin')
def admissions():
    conn = get_db(); data = {'unassigned': conn.execute("SELECT id, full_name, username FROM users WHERE role='Student' AND room_id IS NULL").fetchall(), 'rooms': conn.execute("SELECT * FROM rooms").fetchall()}; conn.close(); return render_template('admissions.html', **data)

@app.route('/rooms', methods=['GET', 'POST'])
@login_required
@role_required('Admin')
def rooms():
    conn = get_db()
    if request.method == 'POST':
        try: 
            conn.execute("INSERT INTO rooms (room_number, capacity) VALUES (?, ?)", (request.form['room_no'], request.form['capacity']))
            conn.commit()
            flash("Room added successfully", "success")
        except sqlite3.IntegrityError:
            flash("Room number already exists", "danger")
        except Exception as e:
            flash("An unexpected error occurred.", "danger")
        finally: 
            conn.close()
        return redirect(url_for('rooms'))
    rooms_list = conn.execute("SELECT * FROM rooms").fetchall(); conn.close(); return render_template('rooms.html', rooms=rooms_list)

@app.route('/assign_room', methods=['POST'])
@login_required
@role_required('Admin')
def assign_room():
    conn = get_db()
    try:
        room_id = request.form['room_id']
        student_id = request.form['student_id']

        # 1. Get the target room's total capacity and room number
        room = conn.execute("SELECT capacity, room_number FROM rooms WHERE id=?", (room_id,)).fetchone()
        
        if not room:
            flash("Error: Selected room does not exist.", "danger")
            return redirect(url_for('admissions'))

        # 2. Count how many students are currently assigned to this room
        current_occupancy = conn.execute("SELECT COUNT(*) FROM users WHERE room_id=?", (room_id,)).fetchone()[0]

        # 3. Block assignment if the room is at or over capacity
        if current_occupancy >= room['capacity']:
            flash(f"Assignment Failed: Room {room['room_number']} is full (Capacity: {room['capacity']} beds).", "danger")
            return redirect(url_for('admissions'))

        # 4. If space is available, proceed with the assignment
        conn.execute("UPDATE users SET room_id=? WHERE id=?", (room_id, student_id))
        conn.commit()
        flash(f"Success: Student assigned to Room {room['room_number']}.", "success")
        
    except Exception as e:
        flash("An unexpected error occurred while assigning the room.", "danger")
    finally:
        conn.close()
        
    return redirect(url_for('admissions'))

@app.route('/helpdesk')
@login_required
@role_required('Admin')
def helpdesk():
    conn = get_db(); data = {'leaves': conn.execute("SELECT l.*, u.full_name FROM leave_requests l JOIN users u ON l.user_id=u.id WHERE l.status='Pending'").fetchall(), 'complaints': conn.execute("SELECT c.*, u.full_name, r.room_number FROM complaints c JOIN users u ON c.user_id=u.id LEFT JOIN rooms r ON u.room_id=r.id WHERE c.status='Pending'").fetchall()}; conn.close(); return render_template('helpdesk.html', **data)

@app.route('/submit_notice', methods=['POST'])
@login_required
@role_required('Admin')
def submit_notice():
    conn = get_db(); conn.execute("INSERT INTO notices (title, message) VALUES (?, ?)", (request.form['title'], request.form['message'])); conn.commit(); conn.close(); flash("Notice Broadcasted", "success"); return redirect(url_for('helpdesk'))

@app.route('/action/<atype>/<int:id>/<decision>')
@login_required
@role_required('Admin')
def action(atype, id, decision):
    conn = get_db(); status = 'Approved' if decision == 'approve' else 'Rejected'
    if atype == 'complaint': status = 'Resolved'
    table = 'leave_requests' if atype == 'leave' else 'complaints'
    conn.execute(f"UPDATE {table} SET status=? WHERE id=?", (status, id)); conn.commit(); conn.close(); flash("Status updated", "success"); return redirect(url_for('helpdesk'))

@app.route('/students')
@login_required
@role_required('Admin')
def students():
    conn = get_db()
    student_list = conn.execute("SELECT u.*, r.room_number FROM users u LEFT JOIN rooms r ON u.room_id = r.id WHERE u.role='Student' ORDER BY u.full_name ASC").fetchall()
    conn.close()
    return render_template('students.html', students=student_list)

@app.route('/analytics')
@login_required
@role_required('Admin')
def analytics():
    conn = get_db()
    all_complaints = conn.execute("SELECT c.*, u.username, r.room_number FROM complaints c JOIN users u ON c.user_id=u.id LEFT JOIN rooms r ON u.room_id=r.id ORDER BY c.id DESC").fetchall()
    gate_history = conn.execute("SELECT g.*, u.username FROM gate_logs g JOIN users u ON g.user_id=u.id ORDER BY g.out_time DESC").fetchall()
    dates = []; present_counts = []; absent_counts = []
    for i in range(6, -1, -1):
        d = (datetime.date.today() - datetime.timedelta(days=i)).isoformat(); dates.append(d)
        p = conn.execute("SELECT COUNT(*) FROM attendance WHERE date=? AND status='Present'", (d,)).fetchone()[0]
        a = conn.execute("SELECT COUNT(*) FROM attendance WHERE date=? AND status='Absent'", (d,)).fetchone()[0]
        present_counts.append(p); absent_counts.append(a)
    conn.close(); return render_template('analytics.html', complaints=all_complaints, gate_logs=gate_history, dates=json.dumps(dates), present=json.dumps(present_counts), absent=json.dumps(absent_counts))

@app.route('/admin_add_student', methods=['POST'])
@login_required
@role_required('Admin')
def admin_add_student():
    conn = get_db()
    try: 
        conn.execute("INSERT INTO users (username, full_name, role, is_verified) VALUES (?, ?, 'Student', 0)", (request.form['email'], request.form['full_name']))
        conn.commit()
        flash("Student Added Successfully", "success")
    except sqlite3.IntegrityError: 
        flash("Error: Email already exists", "danger")
    finally:
        conn.close()
    return redirect(url_for('admissions'))

@app.route('/delete_student/<int:student_id>', methods=['POST'])
@login_required
@role_required('Admin')
def delete_student(student_id):
    conn = get_db()
    try:
        # Verify the student exists
        student = conn.execute("SELECT full_name FROM users WHERE id=? AND role='Student'", (student_id,)).fetchone()
        
        if not student:
            flash("Student not found.", "danger")
            return redirect(url_for('students'))

        # 1. Delete all related records referencing this user_id to prevent orphaned data
        tables_with_user_id = [
            'attendance', 'dues', 'complaints', 'leave_requests', 
            'gate_logs', 'vehicles', 'laundry_logs', 'cleaning'
        ]
        for table in tables_with_user_id:
            conn.execute(f"DELETE FROM {table} WHERE user_id=?", (student_id,))
            
        # 2. The visitors table uses 'student_id' instead of 'user_id', so delete that specifically
        conn.execute("DELETE FROM visitors WHERE student_id=?", (student_id,))

        # 3. Finally, delete the student's main account
        conn.execute("DELETE FROM users WHERE id=?", (student_id,))
        
        conn.commit()
        flash(f"Student '{student['full_name']}' and all associated records were permanently deleted.", "success")
        
    except Exception as e:
        flash("An error occurred while trying to delete the student data.", "danger")
    finally:
        conn.close()
        
    return redirect(url_for('students'))

@app.route('/download_template')
@login_required
@role_required('Admin')
def download_template():
    output = StringIO()
    writer = csv.writer(output)
    writer.writerow(['Full Name', 'Email'])
    writer.writerow(['Rahul Verma', 'rahul@hostel.com'])
    return Response(output.getvalue(), mimetype="text/csv", headers={"Content-Disposition":"attachment;filename=student_template.csv"})

@app.route('/upload_students', methods=['POST'])
@login_required
@role_required('Admin')
def upload_students():
    if 'file' not in request.files: 
        flash("No file selected.", "danger")
        return redirect(url_for('admissions'))
        
    file = request.files['file']
    
    if file.filename == '':
        flash("No file selected.", "danger")
        return redirect(url_for('admissions'))
        
    if not file.filename.endswith('.csv'):
        flash("Invalid file format! Please upload a .csv file.", "danger")
        return redirect(url_for('admissions'))
        
    try:
        stream = StringIO(file.stream.read().decode("UTF8"), newline=None)
        csv_input = csv.reader(stream)
        next(csv_input, None) 
        
        conn = get_db()
        added = 0
        for row in csv_input:
            if len(row) >= 2:
                try:
                    conn.execute("INSERT INTO users (full_name, username, role, is_verified) VALUES (?, ?, 'Student', 0)", 
                                 (row[0], row[1]))
                    added += 1
                except sqlite3.IntegrityError: 
                    pass 
        conn.commit()
        flash(f"{added} Students Uploaded Successfully!", "success")
    except Exception as e:
        flash("Failed to read the file. Please check the template format.", "danger")
    finally:
        if 'conn' in locals():
            conn.close()
            
    return redirect(url_for('admissions'))

@app.route('/mark_attendance', methods=['POST'])
@login_required
@role_required('Admin')
def mark_attendance():
    conn = get_db()
    today = datetime.date.today().isoformat()
    try:
        for key in request.form:
            if key.startswith('attendance_'):
                uid = key.split('_')[1]
                status = request.form[key]
                existing = conn.execute("SELECT id FROM attendance WHERE user_id=? AND date=?", (uid, today)).fetchone()
                
                if existing: 
                    conn.execute("UPDATE attendance SET status=? WHERE id=?", (status, existing['id']))
                else: 
                    conn.execute("INSERT INTO attendance (user_id, date, status) VALUES (?, ?, ?)", (uid, today, status))
        conn.commit()
        flash("Attendance Saved", "success")
    except Exception as e:
        flash("An error occurred while saving attendance.", "danger")
    finally:
        conn.close() 
        
    return redirect(url_for('dashboard'))

@app.route('/add_due', methods=['POST'])
@login_required
@role_required('Admin')
def add_due():
    conn = get_db()
    try:
        conn.execute("INSERT INTO dues (user_id, amount, reason) VALUES (?, ?, ?)", 
                     (request.form['student_id'], request.form['amount'], request.form['reason']))
        conn.execute("UPDATE users SET balance = balance + ? WHERE id=?", 
                     (request.form['amount'], request.form['student_id']))
        conn.commit()
        flash("Fee Assigned Successfully", "success")
    except Exception as e:
        flash("An error occurred while assigning the fee.", "danger")
    finally:
        conn.close() 
    return redirect(url_for('dashboard'))

# --- COOK / MESS ROUTES ---
@app.route('/mess_dashboard')
@login_required
@role_required('Cook', 'Admin')
def mess_dashboard():
    conn = get_db(); day_name = datetime.datetime.now().strftime('%A')
    menu = conn.execute("SELECT * FROM mess_menu WHERE day=?", (day_name,)).fetchone()
    stats = {'plates_needed': conn.execute("SELECT COUNT(*) FROM attendance WHERE date=? AND status='Present'", (datetime.date.today().isoformat(),)).fetchone()[0], 'on_leave': conn.execute("SELECT COUNT(*) FROM attendance WHERE date=? AND status='Absent'", (datetime.date.today().isoformat(),)).fetchone()[0]}
    data = {'menu': menu, 'stats': stats, 'day': day_name, 'date': datetime.datetime.now().strftime('%B %d, %Y')}
    conn.close(); return render_template('mess_dashboard.html', **data)

@app.route('/update_daily_menu', methods=['POST'])
@login_required
@role_required('Cook', 'Admin')
def update_daily_menu():
    conn = get_db(); conn.execute("UPDATE mess_menu SET breakfast=?, lunch=?, dinner=? WHERE day=?", (request.form['breakfast'], request.form['lunch'], request.form['dinner'], datetime.datetime.now().strftime('%A'))); conn.commit(); conn.close(); return redirect(url_for('mess_dashboard'))

@app.route('/manage_menu', methods=['GET', 'POST'])
@login_required
@role_required('Admin', 'Cook')
def manage_menu():
    conn = get_db()
    if request.method == 'POST':
        for d in ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']: 
            conn.execute("UPDATE mess_menu SET breakfast=?, lunch=?, dinner=? WHERE day=?", 
                         (request.form.get(f'b_{d}', 'Not Set'), request.form.get(f'l_{d}', 'Not Set'), request.form.get(f'd_{d}', 'Not Set'), d))
        conn.commit(); flash("Weekly Menu Updated", "success"); return redirect(url_for('dashboard'))
    menu = conn.execute("SELECT * FROM mess_menu").fetchall(); conn.close(); return render_template('manage_menu.html', menu=menu)

# --- SECURITY / GUARD ROUTES ---
@app.route('/security_dashboard')
@login_required
@role_required('Security', 'Admin')
def security_dashboard():
    conn = get_db()
    students_out = conn.execute("SELECT g.*, u.username, u.full_name, u.profile_pic, r.room_number FROM gate_logs g JOIN users u ON g.user_id = u.id LEFT JOIN rooms r ON u.room_id = r.id WHERE g.status='OUT'").fetchall()
    active_visitors = conn.execute("SELECT v.*, u.full_name FROM visitors v LEFT JOIN users u ON v.student_id=u.id WHERE v.check_out IS NULL").fetchall()
    all_students = conn.execute("SELECT id, username, full_name, room_id FROM users WHERE role='Student' ORDER BY full_name").fetchall()
    stats = {'total_out': len(students_out), 'total_visitors': len(active_visitors)}
    data = {'students_out': students_out, 'all_students': all_students, 'active_visitors': active_visitors, 'stats': stats, 'today_date': datetime.datetime.now().strftime('%B %d, %Y')}
    conn.close(); return render_template('security_dashboard.html', **data)

@app.route('/gate_out', methods=['POST'])
@login_required
@role_required('Security', 'Admin')
def gate_out():
    conn = get_db()
    try:
        conn.execute("INSERT INTO gate_logs (user_id, reason) VALUES (?, ?)", 
                     (request.form['student_id'], request.form['reason']))
        conn.commit()
        flash("Student marked OUT successfully.", "success")
    except Exception as e:
        flash("Database error: Could not log exit.", "danger")
    finally:
        conn.close()
    return redirect(url_for('security_dashboard'))

@app.route('/gate_in/<int:log_id>')
@login_required
@role_required('Security', 'Admin')
def gate_in(log_id):
    conn = get_db(); conn.execute("UPDATE gate_logs SET in_time=CURRENT_TIMESTAMP, status='IN' WHERE id=?", (log_id,)); conn.commit(); conn.close(); return redirect(url_for('security_dashboard'))

@app.route('/add_visitor', methods=['POST'])
@login_required
@role_required('Security', 'Admin')
def add_visitor():
    conn = get_db()
    visitor_name = request.form['visitor_name']
    relation = request.form['relation']
    visit_type = request.form.get('visit_type')
    
    student_id = request.form.get('student_id') if visit_type == 'student' else None
    
    conn.execute("INSERT INTO visitors (student_id, visitor_name, relation) VALUES (?, ?, ?)", (student_id, visitor_name, relation))
    conn.commit(); conn.close()
    flash("Visitor Pass Issued", "success")
    return redirect(url_for('dashboard') if session['role'] == 'Admin' else url_for('security_dashboard'))

@app.route('/checkout_visitor/<int:visitor_id>')
@login_required
@role_required('Security', 'Admin')
def checkout_visitor(visitor_id):
    conn = get_db(); conn.execute("UPDATE visitors SET check_out=? WHERE id=?", (datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), visitor_id)); conn.commit(); conn.close(); flash("Checked Out Successfully", "success"); return redirect(url_for('dashboard') if session['role'] == 'Admin' else url_for('security_dashboard'))

@app.route('/admin_services')
@login_required
@role_required('Admin')
def admin_services():
    conn = get_db()
    
    cleaning_reqs = conn.execute("""
        SELECT c.*, u.full_name, r.room_number 
        FROM cleaning c 
        JOIN users u ON c.user_id = u.id 
        LEFT JOIN rooms r ON u.room_id = r.id 
        ORDER BY c.request_date DESC
    """).fetchall()
    
    laundry_logs = conn.execute("""
        SELECT l.*, u.full_name, r.room_number 
        FROM laundry_logs l 
        JOIN users u ON l.user_id = u.id 
        LEFT JOIN rooms r ON u.room_id = r.id 
        ORDER BY l.date_given DESC
    """).fetchall()
    
    vehicles = conn.execute("""
        SELECT v.*, u.full_name, r.room_number 
        FROM vehicles v 
        JOIN users u ON v.user_id = u.id 
        LEFT JOIN rooms r ON u.room_id = r.id
    """).fetchall()
    
    staff = conn.execute("SELECT * FROM users WHERE role NOT IN ('Admin', 'Student') ORDER BY role").fetchall()
    students = conn.execute("SELECT id, full_name, username FROM users WHERE role = 'Student'").fetchall()
    
    conn.close()
    return render_template('admin_services.html', cleaning=cleaning_reqs, laundry=laundry_logs, vehicles=vehicles, staff=staff, students=students)

@app.route('/add_staff', methods=['POST'])
@login_required
@role_required('Admin')
def add_staff():
    conn = get_db()
    full_name = request.form['full_name']
    email = request.form['email']
    role = request.form['role']
    password = generate_password_hash("Staff@123") 
    
    try:
        conn.execute("INSERT INTO users (username, full_name, password, role, is_verified) VALUES (?, ?, ?, ?, 1)", 
                     (email, full_name, password, role))
        conn.commit()
        flash(f"{role} account created successfully! Default password is: Staff@123", "success")
    except sqlite3.IntegrityError:
        flash("Error: That email is already registered.", "danger")
    finally:
        conn.close()
    return redirect(url_for('admin_services'))

if __name__ == '__main__':
    create_tables()
    app.run(debug=True)