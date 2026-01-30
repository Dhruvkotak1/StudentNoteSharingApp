import os
import boto3
from flask import Flask, render_template, redirect, url_for, request, flash
from werkzeug.utils import secure_filename
from werkzeug.security import generate_password_hash, check_password_hash
from flask_login import LoginManager, login_user, login_required, logout_user, current_user
from dotenv import load_dotenv

# Import our database models
from models import db, User, Note

# Load environment variables from .env file
load_dotenv()

app = Flask(__name__)
app.config['SECRET_KEY'] = os.getenv('SECRET_KEY')
app.config['SQLALCHEMY_DATABASE_URI'] = os.getenv('DATABASE_URL')

# Initialize Extensions
db.init_app(app)
login_manager = LoginManager()
login_manager.login_view = 'login'
login_manager.init_app(app)

# AWS S3 Configuration
s3_client = boto3.client(
    's3',
    aws_access_key_id=os.getenv('AWS_ACCESS_KEY_ID'),
    aws_secret_access_key=os.getenv('AWS_SECRET_ACCESS_KEY'),
    region_name=os.getenv('AWS_REGION')
)
BUCKET_NAME = os.getenv('AWS_BUCKET_NAME')

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

# --- Helper Functions for AWS ---
def upload_file_to_s3(file, object_name):
    try:
        s3_client.upload_fileobj(file, BUCKET_NAME, object_name)
        # Generate the Public URL (Assuming bucket is public-read or using presigned URLs)
        # For simplicity in this demo, we construct the standard S3 URL
        location = s3_client.get_bucket_location(Bucket=BUCKET_NAME)['LocationConstraint']
        region = location if location else 'us-east-1'
        url = f"https://{BUCKET_NAME}.s3.{region}.amazonaws.com/{object_name}"
        return url
    except Exception as e:
        print(f"Something happened: {e}")
        return None

def delete_file_from_s3(filename):
    try:
        s3_client.delete_object(Bucket=BUCKET_NAME, Key=filename)
        return True
    except Exception as e:
        print(f"Error deleting from S3: {e}")
        return False

# --- Routes ---

@app.route('/')
def home():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))
    return redirect(url_for('login'))

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')
        
        if User.query.filter_by(username=username).first():
            flash('Username already exists.')
            return redirect(url_for('register'))
            
        new_user = User(username=username, password=generate_password_hash(password))
        db.session.add(new_user)
        db.session.commit()
        
        login_user(new_user)
        return redirect(url_for('dashboard'))
        
    return render_template('register.html')

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')
        user = User.query.filter_by(username=username).first()
        
        if user and check_password_hash(user.password, password):
            login_user(user)
            return redirect(url_for('dashboard'))
        else:
            flash('Login failed. Check details.')
            
    return render_template('login.html')

@app.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect(url_for('login'))

@app.route('/dashboard')
@login_required
def dashboard():
    # Show all notes from all students
    all_notes = Note.query.order_by(Note.timestamp.desc()).all()
    return render_template('dashboard.html', notes=all_notes, user=current_user)

@app.route('/upload', methods=['GET', 'POST'])
@login_required
def upload():
    if request.method == 'POST':
        title = request.form.get('title')
        file = request.files['file']
        
        if file:
            filename = secure_filename(file.filename)
            # Make filename unique to avoid overwriting (e.g., append timestamp or user id)
            unique_filename = f"{current_user.id}_{filename}"
            
            # 1. Upload to AWS S3
            file_url = upload_file_to_s3(file, unique_filename)
            
            if file_url:
                # 2. Save Metadata to Database
                new_note = Note(title=title, filename=unique_filename, s3_url=file_url, author=current_user)
                db.session.add(new_note)
                db.session.commit()
                flash('Note uploaded successfully!')
                return redirect(url_for('dashboard'))
            else:
                flash('Error uploading file to Cloud.')
                
    return render_template('upload.html')

@app.route('/delete/<int:note_id>')
@login_required
def delete_note(note_id):
    note = Note.query.get_or_404(note_id)
    
    # Check if the current user is the owner
    if note.author.id != current_user.id:
        flash('You do not have permission to delete this note.')
        return redirect(url_for('dashboard'))
        
    # 1. Delete from AWS S3
    if delete_file_from_s3(note.filename):
        # 2. Delete from Database
        db.session.delete(note)
        db.session.commit()
        flash('Note deleted.')
    else:
        flash('Error deleting file from Cloud.')
        
    return redirect(url_for('dashboard'))

if __name__ == '__main__':
    with app.app_context():
        db.create_all() # Creates the local SQLite DB if not exists
    app.run(debug=True)