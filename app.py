"""
Blissful Abodes Hotel Booking System
==================================
A beginner-friendly, single-file Flask web application demonstrating:
- Role-based authentication (guest, staff, admin) with Werkzeug password hashing
- Local JSON fallback mode (USE_AWS=false) for instant testing without AWS
- Amazon DynamoDB storage (BlissfulUsers, BlissfulRooms, BlissfulBookings)
- Amazon SNS email subscriptions & automated booking/cancellation alerts
- IAM Role compatibility (no hardcoded AWS keys in source code)
- CLI setup command: python app.py --setup-aws
"""

import argparse
from datetime import date, datetime, timedelta
from decimal import Decimal
from functools import wraps
import json
import os
import uuid

import boto3
from boto3.dynamodb.conditions import Attr
from botocore.exceptions import BotoCoreError, ClientError
from dotenv import load_dotenv
from flask import Flask, flash, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

# Load environment variables from .env file (if present)
load_dotenv()

# ---------------------------------------------------------------------------
# App & AWS Configuration
# ---------------------------------------------------------------------------
app = Flask(__name__)
app.secret_key = os.getenv("FLASK_SECRET_KEY", "blissful-abodes-dev-secret-key")

# Toggle between Local Mode (false) and AWS DynamoDB/SNS Mode (true)
USE_AWS = os.getenv("USE_AWS", "false").strip().lower() == "true"
AWS_REGION = os.getenv("AWS_REGION", "us-east-1").strip() or "us-east-1"
SNS_TOPIC_ARN = os.getenv("SNS_TOPIC_ARN", "").strip()
SNS_TOPIC_NAME = "BlissfulAbodesBookingAlerts"

# DynamoDB table names (Milestone 3)
USERS_TABLE = "BlissfulUsers"
ROOMS_TABLE = "BlissfulRooms"
BOOKINGS_TABLE = "BlissfulBookings"

# Local JSON storage file used when USE_AWS=false
LOCAL_DATA_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "local_data.json")

# Valid user roles and booking statuses
VALID_ROLES = ("guest", "staff", "admin")
BOOKING_STATUSES = ("Confirmed", "Checked-In", "Checked-Out", "Cancelled")

# 6 sample hotel rooms seeded in Local Mode and by `python app.py --setup-aws`
SAMPLE_ROOMS = [
    {
        "room_id": "room-101",
        "name": "Sunrise Deluxe Suite",
        "room_type": "Suite",
        "price_per_night": 189.0,
        "capacity": 2,
        "description": "Bright corner suite with panoramic city views, a plush king bed, and a private espresso bar.",
        "amenities": ["King Bed", "Free Wi-Fi", "Ocean Balcony", "Breakfast Included"],
        "image_url": "https://picsum.photos/seed/blissful-suite-101/800/500",
        "is_available": True,
    },
    {
        "room_id": "room-102",
        "name": "Garden View Twin",
        "room_type": "Standard",
        "price_per_night": 115.0,
        "capacity": 2,
        "description": "Cozy, peaceful room overlooking our manicured courtyard garden with two twin beds.",
        "amenities": ["2 Twin Beds", "Free Wi-Fi", "Courtyard View", "Smart TV"],
        "image_url": "https://picsum.photos/seed/blissful-garden-102/800/500",
        "is_available": True,
    },
    {
        "room_id": "room-201",
        "name": "Executive Business King",
        "room_type": "Deluxe",
        "price_per_night": 155.0,
        "capacity": 2,
        "description": "Designed for business and leisure travelers with an ergonomic workspace and high-speed fiber.",
        "amenities": ["King Bed", "Work Desk", "High-Speed Wi-Fi", "Rain Shower"],
        "image_url": "https://picsum.photos/seed/blissful-exec-201/800/500",
        "is_available": True,
    },
    {
        "room_id": "room-202",
        "name": "Family Haven Double",
        "room_type": "Family",
        "price_per_night": 220.0,
        "capacity": 4,
        "description": "Spacious family accommodation featuring two queen beds, a lounge sofa, and kid-friendly perks.",
        "amenities": ["2 Queen Beds", "Lounge Sofa", "Mini Fridge", "Free Parking"],
        "image_url": "https://picsum.photos/seed/blissful-family-202/800/500",
        "is_available": True,
    },
    {
        "room_id": "room-301",
        "name": "Skyline Penthouse",
        "room_type": "Penthouse",
        "price_per_night": 350.0,
        "capacity": 4,
        "description": "Top-floor luxury penthouse offering a private wraparound terrace, soaking tub, and butler service.",
        "amenities": ["Master Suite", "Private Terrace", "Soaking Tub", "Lounge Access"],
        "image_url": "https://picsum.photos/seed/blissful-penthouse-301/800/500",
        "is_available": True,
    },
    {
        "room_id": "room-302",
        "name": "Serenity Studio",
        "room_type": "Standard",
        "price_per_night": 99.0,
        "capacity": 1,
        "description": "Minimalist solo retreat crafted for restful sleep, quiet study, and effortless comfort.",
        "amenities": ["Queen Bed", "Free Wi-Fi", "Noise Insulation", "Coffee Maker"],
        "image_url": "https://picsum.photos/seed/blissful-studio-302/800/500",
        "is_available": True,
    },
]


# ---------------------------------------------------------------------------
# AWS Client Helpers (IAM Role & Sandbox Credential Compatible)
# ---------------------------------------------------------------------------
def get_dynamodb_resource():
    """Return a boto3 DynamoDB resource using AWS_REGION (no hardcoded keys)."""
    return boto3.resource("dynamodb", region_name=AWS_REGION)


def get_dynamodb_client():
    """Return a boto3 DynamoDB low-level client using AWS_REGION."""
    return boto3.client("dynamodb", region_name=AWS_REGION)


def get_sns_client():
    """Return a boto3 SNS client using AWS_REGION (no hardcoded keys)."""
    return boto3.client("sns", region_name=AWS_REGION)


def to_dynamodb_item(value):
    """Recursively convert Python floats into Decimal objects for DynamoDB."""
    if isinstance(value, float):
        return Decimal(str(round(value, 2)))
    if isinstance(value, dict):
        return {k: to_dynamodb_item(v) for k, v in value.items()}
    if isinstance(value, list):
        return [to_dynamodb_item(item) for item in value]
    return value


def from_dynamodb_item(value):
    """Recursively convert DynamoDB Decimal objects back to int or float."""
    if isinstance(value, Decimal):
        return int(value) if value % 1 == 0 else float(value)
    if isinstance(value, dict):
        return {k: from_dynamodb_item(v) for k, v in value.items()}
    if isinstance(value, list):
        return [from_dynamodb_item(item) for item in value]
    return value


def scan_all_items(table, filter_expression=None):
    """Scan an entire DynamoDB table cleanly, handling pagination automatically."""
    items = []
    scan_kwargs = {}
    if filter_expression is not None:
        scan_kwargs["FilterExpression"] = filter_expression

    while True:
        response = table.scan(**scan_kwargs)
        items.extend(from_dynamodb_item(item) for item in response.get("Items", []))
        last_key = response.get("LastEvaluatedKey")
        if not last_key:
            break
        scan_kwargs["ExclusiveStartKey"] = last_key
    return items


# ---------------------------------------------------------------------------
# Local JSON Mode Helpers (used when USE_AWS=false)
# ---------------------------------------------------------------------------
def load_local_data():
    """Load users, rooms, and bookings from local_data.json; seed sample rooms if empty."""
    if not os.path.exists(LOCAL_DATA_FILE):
        initial_data = {
            "users": [],
            "rooms": [dict(room) for room in SAMPLE_ROOMS],
            "bookings": [],
        }
        save_local_data(initial_data)
        return initial_data

    with open(LOCAL_DATA_FILE, "r", encoding="utf-8") as file:
        data = json.load(file)

    data.setdefault("users", [])
    data.setdefault("rooms", [])
    data.setdefault("bookings", [])

    # Seed sample rooms automatically if the rooms list is empty
    if not data["rooms"]:
        data["rooms"] = [dict(room) for room in SAMPLE_ROOMS]
        save_local_data(data)

    return data


def save_local_data(data):
    """Persist users, rooms, and bookings to local_data.json."""
    with open(LOCAL_DATA_FILE, "w", encoding="utf-8") as file:
        json.dump(data, file, indent=2)


# ---------------------------------------------------------------------------
# Unified Data Access Functions (Switches Automatically Between Local & AWS)
# ---------------------------------------------------------------------------
def db_get_user(email):
    """Fetch a single user record by email (case-insensitive)."""
    email = email.strip().lower()
    if USE_AWS:
        table = get_dynamodb_resource().Table(USERS_TABLE)
        response = table.get_item(Key={"email": email})
        item = response.get("Item")
        return from_dynamodb_item(item) if item else None

    data = load_local_data()
    return next((u for u in data["users"] if u["email"].lower() == email), None)


def db_create_user(user):
    """Save a new user record to DynamoDB or local_data.json."""
    if USE_AWS:
        table = get_dynamodb_resource().Table(USERS_TABLE)
        table.put_item(Item=to_dynamodb_item(user))
        return

    data = load_local_data()
    data["users"].append(user)
    save_local_data(data)


def db_get_all_users():
    """Return all registered users (without exposing password hashes in UI)."""
    if USE_AWS:
        table = get_dynamodb_resource().Table(USERS_TABLE)
        users = scan_all_items(table)
    else:
        users = load_local_data()["users"]
    return sorted(users, key=lambda u: u.get("created_at", ""), reverse=True)


def db_get_all_rooms():
    """Return all hotel rooms sorted by room_id."""
    if USE_AWS:
        table = get_dynamodb_resource().Table(ROOMS_TABLE)
        rooms = scan_all_items(table)
    else:
        rooms = load_local_data()["rooms"]
    return sorted(rooms, key=lambda r: r.get("room_id", ""))


def db_get_room(room_id):
    """Fetch a single room by its room_id."""
    if USE_AWS:
        table = get_dynamodb_resource().Table(ROOMS_TABLE)
        response = table.get_item(Key={"room_id": room_id})
        item = response.get("Item")
        return from_dynamodb_item(item) if item else None

    data = load_local_data()
    return next((r for r in data["rooms"] if r["room_id"] == room_id), None)


def db_save_room(room):
    """Create or update a room record."""
    if USE_AWS:
        table = get_dynamodb_resource().Table(ROOMS_TABLE)
        table.put_item(Item=to_dynamodb_item(room))
        return

    data = load_local_data()
    for idx, existing in enumerate(data["rooms"]):
        if existing["room_id"] == room["room_id"]:
            data["rooms"][idx] = room
            save_local_data(data)
            return
    data["rooms"].append(room)
    save_local_data(data)


def db_delete_room(room_id):
    """Delete a room record by room_id."""
    if USE_AWS:
        table = get_dynamodb_resource().Table(ROOMS_TABLE)
        table.delete_item(Key={"room_id": room_id})
        return

    data = load_local_data()
    data["rooms"] = [r for r in data["rooms"] if r["room_id"] != room_id]
    save_local_data(data)


def db_get_all_bookings():
    """Return all bookings sorted newest first."""
    if USE_AWS:
        table = get_dynamodb_resource().Table(BOOKINGS_TABLE)
        bookings = scan_all_items(table)
    else:
        bookings = load_local_data()["bookings"]
    return sorted(bookings, key=lambda b: b.get("created_at", ""), reverse=True)


def db_get_bookings_by_user(email):
    """Return bookings belonging to a specific guest email."""
    email = email.strip().lower()
    if USE_AWS:
        table = get_dynamodb_resource().Table(BOOKINGS_TABLE)
        bookings = scan_all_items(table, filter_expression=Attr("user_email").eq(email))
    else:
        bookings = [b for b in load_local_data()["bookings"] if b.get("user_email", "").lower() == email]
    return sorted(bookings, key=lambda b: b.get("created_at", ""), reverse=True)


def db_get_booking(booking_id):
    """Fetch a single booking by booking_id."""
    if USE_AWS:
        table = get_dynamodb_resource().Table(BOOKINGS_TABLE)
        response = table.get_item(Key={"booking_id": booking_id})
        item = response.get("Item")
        return from_dynamodb_item(item) if item else None

    data = load_local_data()
    return next((b for b in data["bookings"] if b["booking_id"] == booking_id), None)


def db_save_booking(booking):
    """Create or update a booking record."""
    if USE_AWS:
        table = get_dynamodb_resource().Table(BOOKINGS_TABLE)
        table.put_item(Item=to_dynamodb_item(booking))
        return

    data = load_local_data()
    for idx, existing in enumerate(data["bookings"]):
        if existing["booking_id"] == booking["booking_id"]:
            data["bookings"][idx] = booking
            save_local_data(data)
            return
    data["bookings"].append(booking)
    save_local_data(data)


# ---------------------------------------------------------------------------
# Amazon SNS Notification Helpers (Milestone 4)
# ---------------------------------------------------------------------------
def subscribe_email_to_sns(email):
    """
    Subscribe a guest's email address to the configured SNS topic when USE_AWS=true.
    Returns (success: bool, message: str).
    """
    if not USE_AWS:
        return True, "Local Mode active: skipped AWS SNS email subscription."

    if not SNS_TOPIC_ARN:
        return False, "SNS_TOPIC_ARN is not set in .env; skipped email subscription."

    try:
        sns = get_sns_client()
        sns.subscribe(
            TopicArn=SNS_TOPIC_ARN,
            Protocol="email",
            Endpoint=email,
        )
        return True, f"SNS confirmation email sent to {email}. Please check your inbox to confirm alerts."
    except (BotoCoreError, ClientError) as exc:
        app.logger.warning("SNS subscribe failed for %s: %s", email, exc)
        return False, f"Account created, but SNS subscription could not be completed ({exc})."


def publish_booking_notification(booking, action_label):
    """
    Publish a booking or cancellation summary message to Amazon SNS when USE_AWS=true.
    `action_label` should be e.g. 'Booking Confirmed' or 'Booking Cancelled'.
    """
    if not USE_AWS or not SNS_TOPIC_ARN:
        return False

    subject = f"Blissful Abodes - {action_label}: {booking['room_name']}"
    message = (
        f"Blissful Abodes Hotel Notification\n"
        f"==================================\n"
        f"Status: {action_label}\n"
        f"Booking ID: {booking['booking_id']}\n"
        f"Guest: {booking['user_name']} ({booking['user_email']})\n"
        f"Room: {booking['room_name']} ({booking['room_type']})\n"
        f"Check-In: {booking['check_in']}\n"
        f"Check-Out: {booking['check_out']}\n"
        f"Nights: {booking['nights']}\n"
        f"Guests: {booking['guests']}\n"
        f"Total Price: ${booking['total_price']:.2f}\n"
        f"Special Requests: {booking.get('special_requests') or 'None'}\n"
    )

    try:
        sns = get_sns_client()
        sns.publish(
            TopicArn=SNS_TOPIC_ARN,
            Subject=subject[:100],  # AWS SNS Subject limit is 100 characters
            Message=message,
        )
        return True
    except (BotoCoreError, ClientError) as exc:
        app.logger.warning("SNS publish failed for booking %s: %s", booking["booking_id"], exc)
        return False


# ---------------------------------------------------------------------------
# Authentication & Role-Based Access Decorators (Milestone 1)
# ---------------------------------------------------------------------------
def login_required(view_func):
    """Ensure the user is signed in before accessing a protected route."""
    @wraps(view_func)
    def wrapped(*args, **kwargs):
        if "user_email" not in session:
            flash("Please sign in to continue.", "warning")
            return redirect(url_for("login", next=request.path))
        return view_func(*args, **kwargs)
    return wrapped


def role_required(*allowed_roles):
    """Restrict access to users whose session role is in `allowed_roles`."""
    def decorator(view_func):
        @wraps(view_func)
        def wrapped(*args, **kwargs):
            if "user_email" not in session:
                flash("Please sign in to access this page.", "warning")
                return redirect(url_for("login", next=request.path))
            if session.get("user_role") not in allowed_roles:
                flash("You do not have permission to access that page.", "danger")
                return redirect(url_for("index"))
            return view_func(*args, **kwargs)
        return wrapped
    return decorator


@app.context_processor
def inject_global_template_vars():
    """Make app mode and user session details available to all Jinja2 templates."""
    return {
        "use_aws": USE_AWS,
        "aws_region": AWS_REGION,
        "current_user": {
            "email": session.get("user_email"),
            "name": session.get("user_name"),
            "role": session.get("user_role"),
        } if "user_email" in session else None,
    }


# ---------------------------------------------------------------------------
# Booking Validation Helpers
# ---------------------------------------------------------------------------
def parse_date(date_str):
    """Parse YYYY-MM-DD string into a date object, or return None if invalid."""
    try:
        return datetime.strptime(date_str.strip(), "%Y-%m-%d").date()
    except (ValueError, AttributeError):
        return None


def has_overlapping_booking(room_id, check_in_date, check_out_date):
    """Check whether an active booking overlaps the requested date range."""
    active_statuses = {"Confirmed", "Checked-In"}
    for booking in db_get_all_bookings():
        if booking.get("room_id") != room_id or booking.get("status") not in active_statuses:
            continue
        existing_in = parse_date(booking.get("check_in", ""))
        existing_out = parse_date(booking.get("check_out", ""))
        if existing_in and existing_out:
            # Overlap occurs when requested check-in < existing check-out AND check-out > existing check-in
            if check_in_date < existing_out and check_out_date > existing_in:
                return True
    return False


# ---------------------------------------------------------------------------
# Public & Guest Routes
# ---------------------------------------------------------------------------
@app.route("/")
def index():
    """Landing page showing hero search bar and featured hotel rooms."""
    rooms = db_get_all_rooms()
    available_rooms = [r for r in rooms if r.get("is_available", True)]
    featured_rooms = (available_rooms or rooms)[:3]
    room_types = sorted({r.get("room_type", "Standard") for r in rooms})
    return render_template(
        "index.html",
        featured_rooms=featured_rooms,
        total_rooms=len(rooms),
        available_count=len(available_rooms),
        room_types=room_types,
    )


@app.route("/register", methods=["GET", "POST"])
def register():
    """Register a new user (defaults to 'guest', with role option for testing)."""
    if "user_email" in session:
        return redirect(url_for("index"))

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")
        role = request.form.get("role", "guest").strip().lower()

        # Validate form inputs
        if not name or not email or not password:
            flash("Please fill in your name, email, and password.", "danger")
            return render_template("register.html")

        if "@" not in email or "." not in email:
            flash("Please enter a valid email address.", "danger")
            return render_template("register.html")

        if len(password) < 6:
            flash("Password must be at least 6 characters long.", "danger")
            return render_template("register.html")

        if password != confirm_password:
            flash("Passwords do not match.", "danger")
            return render_template("register.html")

        if role not in VALID_ROLES:
            role = "guest"

        if db_get_user(email):
            flash("An account with that email already exists. Please log in.", "warning")
            return redirect(url_for("login"))

        new_user = {
            "email": email,
            "name": name,
            "password_hash": generate_password_hash(password),
            "role": role,
            "created_at": datetime.utcnow().isoformat(timespec="seconds") + "Z",
        }
        db_create_user(new_user)

        # Milestone 4: Subscribe guest emails to Amazon SNS when AWS mode is active
        if role == "guest" and USE_AWS:
            ok, sns_msg = subscribe_email_to_sns(email)
            flash(sns_msg, "info" if ok else "warning")

        # Log the new user in immediately
        session["user_email"] = new_user["email"]
        session["user_name"] = new_user["name"]
        session["user_role"] = new_user["role"]

        flash(f"Welcome to Blissful Abodes, {name}! Signed in as {role}.", "success")
        if role == "admin":
            return redirect(url_for("admin_dashboard"))
        if role == "staff":
            return redirect(url_for("staff_dashboard"))
        return redirect(url_for("rooms"))

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    """Authenticate an existing user and store their profile in the Flask session."""
    if "user_email" in session:
        return redirect(url_for("index"))

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        user = db_get_user(email) if email else None
        if not user or not check_password_hash(user["password_hash"], password):
            flash("Invalid email or password. Please try again.", "danger")
            return render_template("login.html")

        session["user_email"] = user["email"]
        session["user_name"] = user["name"]
        session["user_role"] = user["role"]

        flash(f"Welcome back, {user['name']}!", "success")
        next_url = request.args.get("next")
        if next_url and next_url.startswith("/"):
            return redirect(next_url)

        if user["role"] == "admin":
            return redirect(url_for("admin_dashboard"))
        if user["role"] == "staff":
            return redirect(url_for("staff_dashboard"))
        return redirect(url_for("rooms"))

    return render_template("login.html")


@app.route("/logout")
def logout():
    """Clear the user's session and redirect to the home page."""
    session.clear()
    flash("You have been signed out.", "info")
    return redirect(url_for("index"))


@app.route("/rooms")
def rooms():
    """Browse and filter all hotel rooms by keyword, type, max price, and availability."""
    all_rooms = db_get_all_rooms()
    room_types = sorted({r.get("room_type", "Standard") for r in all_rooms})

    query = request.args.get("q", "").strip().lower()
    selected_type = request.args.get("room_type", "").strip()
    max_price_raw = request.args.get("max_price", "").strip()
    only_available = request.args.get("only_available") == "1"

    filtered = []
    max_price = None
    if max_price_raw:
        try:
            max_price = float(max_price_raw)
        except ValueError:
            max_price = None

    for room in all_rooms:
        if query:
            searchable = " ".join([
                room.get("name", ""),
                room.get("room_type", ""),
                room.get("description", ""),
                " ".join(room.get("amenities", [])),
            ]).lower()
            if query not in searchable:
                continue

        if selected_type and room.get("room_type") != selected_type:
            continue

        if max_price is not None and float(room.get("price_per_night", 0)) > max_price:
            continue

        if only_available and not room.get("is_available", True):
            continue

        filtered.append(room)

    return render_template(
        "rooms.html",
        rooms=filtered,
        room_types=room_types,
        filters={
            "q": request.args.get("q", ""),
            "room_type": selected_type,
            "max_price": max_price_raw,
            "only_available": only_available,
        },
    )


@app.route("/book/<room_id>", methods=["GET", "POST"])
@login_required
def book_room(room_id):
    """Display room booking form and create a confirmed booking."""
    room = db_get_room(room_id)
    if not room:
        flash("That room could not be found.", "danger")
        return redirect(url_for("rooms"))

    today = date.today()
    tomorrow = today + timedelta(days=1)

    if request.method == "POST":
        if not room.get("is_available", True):
            flash("Sorry, this room is currently marked unavailable by hotel staff.", "warning")
            return redirect(url_for("rooms"))

        check_in_str = request.form.get("check_in", "")
        check_out_str = request.form.get("check_out", "")
        guests_raw = request.form.get("guests", "1")
        special_requests = request.form.get("special_requests", "").strip()

        check_in_date = parse_date(check_in_str)
        check_out_date = parse_date(check_out_str)

        if not check_in_date or not check_out_date:
            flash("Please provide valid check-in and check-out dates.", "danger")
            return render_template(
                "book_room.html",
                room=room,
                today=today.isoformat(),
                tomorrow=tomorrow.isoformat(),
            )

        if check_in_date < today:
            flash("Check-in date cannot be in the past.", "danger")
            return render_template(
                "book_room.html",
                room=room,
                today=today.isoformat(),
                tomorrow=tomorrow.isoformat(),
            )

        if check_out_date <= check_in_date:
            flash("Check-out date must be after the check-in date.", "danger")
            return render_template(
                "book_room.html",
                room=room,
                today=today.isoformat(),
                tomorrow=tomorrow.isoformat(),
            )

        try:
            guests = int(guests_raw)
        except ValueError:
            guests = 0

        if guests < 1 or guests > int(room.get("capacity", 1)):
            flash(f"Guest count must be between 1 and {room['capacity']} for this room.", "danger")
            return render_template(
                "book_room.html",
                room=room,
                today=today.isoformat(),
                tomorrow=tomorrow.isoformat(),
            )

        if has_overlapping_booking(room_id, check_in_date, check_out_date):
            flash("This room already has an active reservation for those dates. Please pick different dates.", "warning")
            return render_template(
                "book_room.html",
                room=room,
                today=today.isoformat(),
                tomorrow=tomorrow.isoformat(),
            )

        nights = (check_out_date - check_in_date).days
        total_price = round(nights * float(room["price_per_night"]), 2)
        booking_id = f"BK-{uuid.uuid4().hex[:8].upper()}"

        booking = {
            "booking_id": booking_id,
            "user_email": session["user_email"],
            "user_name": session["user_name"],
            "room_id": room["room_id"],
            "room_name": room["name"],
            "room_type": room["room_type"],
            "check_in": check_in_date.isoformat(),
            "check_out": check_out_date.isoformat(),
            "nights": nights,
            "guests": guests,
            "total_price": total_price,
            "special_requests": special_requests,
            "status": "Confirmed",
            "created_at": datetime.utcnow().isoformat(timespec="seconds") + "Z",
        }
        db_save_booking(booking)

        notified = publish_booking_notification(booking, "Booking Confirmed")
        if USE_AWS and notified:
            flash(f"Booking {booking_id} confirmed! An SNS email alert has been triggered.", "success")
        else:
            flash(f"Booking {booking_id} confirmed for {room['name']} (${total_price:.2f}).", "success")

        return redirect(url_for("my_bookings"))

    return render_template(
        "book_room.html",
        room=room,
        today=today.isoformat(),
        tomorrow=tomorrow.isoformat(),
    )


@app.route("/my-bookings")
@login_required
def my_bookings():
    """Display the signed-in user's booking history."""
    bookings = db_get_bookings_by_user(session["user_email"])
    return render_template("my_bookings.html", bookings=bookings)


@app.route("/cancel-booking/<booking_id>", methods=["POST"])
@login_required
def cancel_booking(booking_id):
    """Allow a guest (or staff/admin) to cancel an active booking and notify SNS."""
    booking = db_get_booking(booking_id)
    if not booking:
        flash("Booking not found.", "danger")
        return redirect(url_for("my_bookings"))

    is_owner = booking.get("user_email") == session.get("user_email")
    is_privileged = session.get("user_role") in ("staff", "admin")
    if not is_owner and not is_privileged:
        flash("You can only cancel your own bookings.", "danger")
        return redirect(url_for("my_bookings"))

    if booking.get("status") == "Cancelled":
        flash("This booking is already cancelled.", "info")
        return redirect(url_for("my_bookings"))

    booking["status"] = "Cancelled"
    db_save_booking(booking)

    notified = publish_booking_notification(booking, "Booking Cancelled")
    if USE_AWS and notified:
        flash(f"Booking {booking_id} cancelled and SNS notification sent.", "info")
    else:
        flash(f"Booking {booking_id} has been cancelled.", "info")

    if session.get("user_role") in ("staff", "admin") and not is_owner:
        return redirect(url_for("staff_dashboard"))
    return redirect(url_for("my_bookings"))


# ---------------------------------------------------------------------------
# Staff Dashboard Routes (Accessible to 'staff' and 'admin')
# ---------------------------------------------------------------------------
@app.route("/staff")
@role_required("staff", "admin")
def staff_dashboard():
    """Staff console to monitor bookings and toggle room availability."""
    bookings = db_get_all_bookings()
    rooms = db_get_all_rooms()

    stats = {
        "total_bookings": len(bookings),
        "confirmed_count": sum(1 for b in bookings if b.get("status") == "Confirmed"),
        "checked_in_count": sum(1 for b in bookings if b.get("status") == "Checked-In"),
        "available_rooms": sum(1 for r in rooms if r.get("is_available", True)),
        "total_rooms": len(rooms),
    }
    return render_template(
        "staff_dashboard.html",
        bookings=bookings,
        rooms=rooms,
        stats=stats,
        booking_statuses=BOOKING_STATUSES,
    )


@app.route("/staff/toggle-room/<room_id>", methods=["POST"])
@role_required("staff", "admin")
def staff_toggle_room(room_id):
    """Toggle a room's availability between Available and Unavailable."""
    room = db_get_room(room_id)
    if not room:
        flash("Room not found.", "danger")
        return redirect(url_for("staff_dashboard"))

    room["is_available"] = not room.get("is_available", True)
    db_save_room(room)
    state_label = "Available" if room["is_available"] else "Unavailable"
    flash(f"{room['name']} is now marked {state_label}.", "success")
    return redirect(url_for("staff_dashboard"))


@app.route("/staff/update-booking/<booking_id>", methods=["POST"])
@role_required("staff", "admin")
def staff_update_booking(booking_id):
    """Update a booking's status (Confirmed, Checked-In, Checked-Out, Cancelled)."""
    booking = db_get_booking(booking_id)
    if not booking:
        flash("Booking not found.", "danger")
        return redirect(url_for("staff_dashboard"))

    new_status = request.form.get("status", "").strip()
    if new_status not in BOOKING_STATUSES:
        flash("Invalid booking status selected.", "danger")
        return redirect(url_for("staff_dashboard"))

    previous_status = booking.get("status")
    booking["status"] = new_status
    db_save_booking(booking)

    if new_status == "Cancelled" and previous_status != "Cancelled":
        publish_booking_notification(booking, "Booking Cancelled by Staff")

    flash(f"Booking {booking_id} updated to {new_status}.", "success")
    return redirect(url_for("staff_dashboard"))


# ---------------------------------------------------------------------------
# Admin Dashboard Routes (Accessible to 'admin' only)
# ---------------------------------------------------------------------------
@app.route("/admin")
@role_required("admin")
def admin_dashboard():
    """Admin overview: manage rooms and view users, bookings, and revenue metrics."""
    rooms = db_get_all_rooms()
    users = db_get_all_users()
    bookings = db_get_all_bookings()

    active_bookings = [b for b in bookings if b.get("status") != "Cancelled"]
    total_revenue = sum(float(b.get("total_price", 0)) for b in active_bookings)

    summary = {
        "total_users": len(users),
        "total_rooms": len(rooms),
        "available_rooms": sum(1 for r in rooms if r.get("is_available", True)),
        "total_bookings": len(bookings),
        "active_bookings": len(active_bookings),
        "total_revenue": round(total_revenue, 2),
    }
    return render_template(
        "admin_dashboard.html",
        rooms=rooms,
        users=users,
        bookings=bookings,
        summary=summary,
    )


@app.route("/admin/add-room", methods=["POST"])
@role_required("admin")
def admin_add_room():
    """Add a new hotel room to DynamoDB or local_data.json."""
    name = request.form.get("name", "").strip()
    room_type = request.form.get("room_type", "Standard").strip() or "Standard"
    price_raw = request.form.get("price_per_night", "0")
    capacity_raw = request.form.get("capacity", "2")
    description = request.form.get("description", "").strip()
    amenities_raw = request.form.get("amenities", "").strip()
    image_url = request.form.get("image_url", "").strip()
    is_available = request.form.get("is_available") == "on"

    if not name or not description:
        flash("Room name and description are required.", "danger")
        return redirect(url_for("admin_dashboard"))

    try:
        price_per_night = round(float(price_raw), 2)
        capacity = int(capacity_raw)
    except ValueError:
        flash("Price and capacity must be valid numbers.", "danger")
        return redirect(url_for("admin_dashboard"))

    if price_per_night <= 0 or capacity < 1:
        flash("Price must be greater than 0 and capacity at least 1.", "danger")
        return redirect(url_for("admin_dashboard"))

    room_id = f"room-{uuid.uuid4().hex[:6]}"
    amenities = [item.strip() for item in amenities_raw.split(",") if item.strip()] or ["Free Wi-Fi"]
    if not image_url:
        image_url = f"https://picsum.photos/seed/{room_id}/800/500"

    new_room = {
        "room_id": room_id,
        "name": name,
        "room_type": room_type,
        "price_per_night": price_per_night,
        "capacity": capacity,
        "description": description,
        "amenities": amenities,
        "image_url": image_url,
        "is_available": is_available,
    }
    db_save_room(new_room)
    flash(f"Added room '{name}' ({room_id}).", "success")
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/delete-room/<room_id>", methods=["POST"])
@role_required("admin")
def admin_delete_room(room_id):
    """Remove a hotel room from DynamoDB or local_data.json."""
    room = db_get_room(room_id)
    if not room:
        flash("Room not found.", "warning")
        return redirect(url_for("admin_dashboard"))

    db_delete_room(room_id)
    flash(f"Deleted room '{room['name']}' ({room_id}).", "info")
    return redirect(url_for("admin_dashboard"))


# ---------------------------------------------------------------------------
# CLI Helper: `python app.py --setup-aws` (Milestones 3 & 4)
# ---------------------------------------------------------------------------
def ensure_dynamodb_table(client, table_name, partition_key):
    """Create a DynamoDB table with PAY_PER_REQUEST billing if it does not already exist."""
    existing_tables = client.list_tables().get("TableNames", [])
    if table_name in existing_tables:
        print(f"[OK] DynamoDB table '{table_name}' already exists.")
        return

    print(f"[..] Creating DynamoDB table '{table_name}' (PK: {partition_key})...")
    client.create_table(
        TableName=table_name,
        AttributeDefinitions=[{"AttributeName": partition_key, "AttributeType": "S"}],
        KeySchema=[{"AttributeName": partition_key, "KeyType": "HASH"}],
        BillingMode="PAY_PER_REQUEST",
    )
    waiter = client.get_waiter("table_exists")
    waiter.wait(TableName=table_name)
    print(f"[OK] DynamoDB table '{table_name}' is ACTIVE.")


def setup_aws_infrastructure():
    """
    Create the 3 DynamoDB tables, create/fetch the SNS topic, and seed 6 sample rooms.
    Run this once after configuring AWS credentials:
        python app.py --setup-aws
    """
    print(f"Starting Blissful Abodes AWS setup in region '{AWS_REGION}'...")

    try:
        dynamodb_client = get_dynamodb_client()
        dynamodb_resource = get_dynamodb_resource()
        sns_client = get_sns_client()

        # 1. Create the 3 required DynamoDB tables
        ensure_dynamodb_table(dynamodb_client, USERS_TABLE, "email")
        ensure_dynamodb_table(dynamodb_client, ROOMS_TABLE, "room_id")
        ensure_dynamodb_table(dynamodb_client, BOOKINGS_TABLE, "booking_id")

        # 2. Create or fetch the SNS topic (create_topic is idempotent by name)
        topic_arn = SNS_TOPIC_ARN
        if topic_arn:
            sns_client.get_topic_attributes(TopicArn=topic_arn)
            print(f"[OK] Using configured SNS topic: {topic_arn}")
        else:
            topic_resp = sns_client.create_topic(Name=SNS_TOPIC_NAME)
            topic_arn = topic_resp["TopicArn"]
            print(f"[OK] SNS topic ready: {topic_arn}")
            print(f"     Add this line to your .env file:\n     SNS_TOPIC_ARN={topic_arn}")

        # 3. Seed 6 sample hotel rooms into BlissfulRooms
        rooms_table = dynamodb_resource.Table(ROOMS_TABLE)
        seeded_count = 0
        for room in SAMPLE_ROOMS:
            existing = rooms_table.get_item(Key={"room_id": room["room_id"]}).get("Item")
            if existing:
                print(f"[OK] Room '{room['room_id']}' ({room['name']}) already exists.")
            else:
                rooms_table.put_item(Item=to_dynamodb_item(room))
                seeded_count += 1
                print(f"[OK] Seeded room '{room['room_id']}' ({room['name']}).")

        print("\nAWS setup complete!")
        print(f"- Region: {AWS_REGION}")
        print(f"- Tables verified: {USERS_TABLE}, {ROOMS_TABLE}, {BOOKINGS_TABLE}")
        print(f"- Sample rooms seeded: {seeded_count} new ({len(SAMPLE_ROOMS)} total)")
        print(f"- SNS Topic ARN: {topic_arn}")
        print("\nNext step: Ensure USE_AWS=true and SNS_TOPIC_ARN are set in your .env file, then run: python app.py")

    except (BotoCoreError, ClientError) as exc:
        print(f"\n[ERROR] AWS setup failed: {exc}")
        print("Tip: Verify your AWS credentials (~/.aws/credentials, env vars, or EC2 IAM Role) and AWS_REGION.")
        raise SystemExit(1) from exc


# ---------------------------------------------------------------------------
# Entry Point
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Blissful Abodes Hotel Booking System")
    parser.add_argument(
        "--setup-aws",
        action="store_true",
        help="Create DynamoDB tables, create/fetch SNS topic, and seed 6 sample rooms.",
    )
    args = parser.parse_args()

    if args.setup_aws:
        setup_aws_infrastructure()
    else:
        if not USE_AWS:
            load_local_data()
        port = int(os.getenv("PORT", "5000"))
        debug_mode = os.getenv("FLASK_DEBUG", "false").strip().lower() == "true"
        app.run(host="0.0.0.0", port=port, debug=debug_mode)
