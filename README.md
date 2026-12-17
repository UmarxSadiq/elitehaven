# Blissful Abodes Hotel Booking System

A beginner-friendly, full-stack hotel booking web application built with **Python (Flask)**, **Jinja2**, **Bootstrap 5**, **Amazon DynamoDB**, and **Amazon SNS**.

It supports two modes out of the box:
- **Local Mode (`USE_AWS=false`)**: Stores users, rooms, and bookings in a local `local_data.json` file so you can run and test the entire app immediately without an AWS account.
- **AWS Cloud Mode (`USE_AWS=true`)**: Uses **Amazon DynamoDB** (`BlissfulUsers`, `BlissfulRooms`, `BlissfulBookings`) and **Amazon SNS** email notifications, compatible with both **Troven Labs AWS Sandbox** credentials and an **EC2 IAM Role**.

---

## Project Structure

```text
.
├── app.py                        # Complete Flask backend, DynamoDB/SNS helpers, & --setup-aws CLI
├── start.bat                     # Double-click Windows launcher (creates venv, installs deps, starts app)
├── requirements.txt              # Python dependencies
├── .env.example                  # Environment variable template
├── README.md                     # Setup, AWS configuration & EC2 deployment guide
└── templates/
    ├── base.html                 # Shared navbar, Bootstrap 5 layout & flash alerts
    ├── index.html                # Landing page with quick search & featured rooms
    ├── register.html             # Registration form (guest, staff, admin roles)
    ├── login.html                # Sign-in page
    ├── rooms.html                # Room browsing & filtering
    ├── book_room.html            # Date/guest booking form with live total estimator
    ├── my_bookings.html          # Guest booking history & cancellation
    ├── staff_dashboard.html      # Staff view to manage bookings & toggle availability
    └── admin_dashboard.html      # Admin view to add/delete rooms & view summary metrics
```

---

## Step 1: Run Locally (No AWS Account Needed)

### Option A: One-Click Start on Windows (`start.bat`)
Double-click **`start.bat`** right inside the project folder (or run `.\start.bat` in PowerShell). On first run, it automatically creates `.env`, sets up `venv`, installs `requirements.txt`, launches Flask, and opens [http://127.0.0.1:5000](http://127.0.0.1:5000) in your browser.

### Option B: Manual Terminal Setup
1. **Create a virtual environment (recommended):**
   ```bash
   python -m venv venv
   ```
   Activate it:
   - **Windows (PowerShell):** `.\venv\Scripts\Activate.ps1`
   - **macOS / Linux / Ubuntu:** `source venv/bin/activate`

2. **Install dependencies:**
   ```bash
   pip install -r requirements.txt
   ```

3. **Create your `.env` file:**
   - **Windows (PowerShell):** `Copy-Item .env.example .env`
   - **macOS / Linux / Ubuntu:** `cp .env.example .env`

   By default, `.env.example` sets `USE_AWS=false`.

4. **Start the Flask server:**
   ```bash
   python app.py
   ```

5. **Open in your browser:**
   Visit [http://127.0.0.1:5000](http://127.0.0.1:5000) (6 sample rooms are seeded automatically into `local_data.json`).

---

## Step 2: Configure Troven Labs AWS Sandbox & Run `--setup-aws`

When you are ready to connect to AWS DynamoDB and SNS from your computer:

1. **Copy your Troven Labs AWS Sandbox credentials** from the Troven Labs portal (`AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, and `AWS_SESSION_TOKEN` if provided).
2. **Set the credentials in your terminal** (do **not** put AWS keys inside `app.py`):

   - **Windows PowerShell:**
     ```powershell
     $env:AWS_ACCESS_KEY_ID="YOUR_ACCESS_KEY"
     $env:AWS_SECRET_ACCESS_KEY="YOUR_SECRET_KEY"
     $env:AWS_SESSION_TOKEN="YOUR_SESSION_TOKEN"
     $env:AWS_REGION="us-east-1"
     ```
   - **macOS / Linux:**
     ```bash
     export AWS_ACCESS_KEY_ID="YOUR_ACCESS_KEY"
     export AWS_SECRET_ACCESS_KEY="YOUR_SECRET_KEY"
     export AWS_SESSION_TOKEN="YOUR_SESSION_TOKEN"
     export AWS_REGION="us-east-1"
     ```
   *(Alternatively, run `aws configure` if using AWS CLI long-term credentials.)*

3. **Run the automated AWS setup command:**
   ```bash
   python app.py --setup-aws
   ```
   This single command automatically:
   - Creates 3 DynamoDB tables (if missing): `BlissfulUsers`, `BlissfulRooms`, and `BlissfulBookings`
   - Creates (or fetches) the SNS topic `BlissfulAbodesBookingAlerts` and prints its `SNS_TOPIC_ARN`
   - Seeds the 6 sample hotel rooms into `BlissfulRooms`

4. **Update your `.env` file:**
   ```env
   FLASK_SECRET_KEY=replace-with-a-strong-random-string
   USE_AWS=true
   AWS_REGION=us-east-1
   SNS_TOPIC_ARN=arn:aws:sns:us-east-1:123456789012:BlissfulAbodesBookingAlerts
   ```

5. **Restart the app:**
   ```bash
   python app.py
   ```
   The top-right badge in the navbar will now display **AWS (us-east-1)**.

> **Important SNS Tip:** When a guest registers in AWS mode, Amazon SNS sends a **"AWS Notification - Subscription Confirmation"** email to their inbox. They must click **Confirm subscription** in that email to receive booking and cancellation notifications.

---

## Step 3: Create an IAM Role for EC2

Never store AWS access keys on an EC2 server. Instead, attach an IAM Role directly to the EC2 instance:

1. Open the **AWS Management Console** and go to **IAM** &rarr; **Roles** &rarr; **Create role**.
2. Under **Trusted entity type**, select **AWS service**.
3. Under **Use case**, select **EC2**, then click **Next**.
4. Search for and attach these two managed policies:
   - `AmazonDynamoDBFullAccess`
   - `AmazonSNSFullAccess`
5. Click **Next**, name the role (for example, `BlissfulAbodesEC2Role`), and click **Create role**.

---

## Step 4: Deploy on an Ubuntu EC2 Instance

1. **Launch an EC2 Instance:**
   - Go to **EC2** &rarr; **Launch instance**.
   - **Name:** `blissful-abodes-server`
   - **AMI:** **Ubuntu Server 22.04 LTS** (or 24.04 LTS), Free tier eligible (`t2.micro` or `t3.micro`).
   - **Key pair:** Select or create a `.pem` key pair so you can SSH in.
   - **Network settings (Security Group):**
     - Allow **SSH (Port 22)** from **My IP**
     - Allow **Custom TCP (Port 5000)** from **Anywhere (`0.0.0.0/0`)** *(or Port 80 if running on HTTP port 80)*
   - **Advanced details &rarr; IAM instance profile:** Select `BlissfulAbodesEC2Role` created in Step 3.
   - Click **Launch instance**.

2. **Connect via SSH and install dependencies:**
   ```bash
   ssh -i "your-key.pem" ubuntu@<EC2_PUBLIC_IP>

   sudo apt update && sudo apt install -y python3-pip python3-venv git
   ```

3. **Upload or clone the project onto the instance, then set up Python:**
   ```bash
   cd blissful-abodes   # or your project folder
   python3 -m venv venv
   source venv/bin/activate
   pip install -r requirements.txt
   ```

4. **Configure `.env` on EC2:**
   ```bash
   cp .env.example .env
   nano .env
   ```
   Set `USE_AWS=true`, `AWS_REGION=us-east-1`, a secure `FLASK_SECRET_KEY`, and your `SNS_TOPIC_ARN`.
   *(If you haven't created the tables/topic yet, run `python app.py --setup-aws` right from EC2 — the IAM role provides permissions automatically!)*

5. **Run the Flask app on Port 5000 (or Port 80):**
   - **Option A — Port 5000 (Quickest):**
     ```bash
     python app.py
     ```
     Open `http://<EC2_PUBLIC_IP>:5000` in your browser.
   - **Option B — Port 80 (Standard Web Port):**
     ```bash
     sudo PORT=80 ./venv/bin/python app.py
     ```
     Open `http://<EC2_PUBLIC_IP>` in your browser.
   - **Keep running in the background after closing SSH:**
     ```bash
     nohup python app.py > app.log 2>&1 &
     ```

---

## Testing Checklist

Use this checklist to verify every milestone:

- [ ] **Landing & Room Search (`/` and `/rooms`):** Verify 6 sample rooms appear and keyword/type/price filters work.
- [ ] **Guest Registration & SNS Subscription (`/register`):** Register as `guest`. Confirm password hashing works and, when `USE_AWS=true`, confirm the SNS subscription email arrives and is confirmed.
- [ ] **Book a Room (`/book/<room_id>`):** Reserve a room for valid future dates. Verify it appears on `/my-bookings` and triggers an SNS confirmation email in AWS mode.
- [ ] **Cancel a Booking (`/my-bookings`):** Cancel the reservation and confirm status changes to `Cancelled` (and triggers an SNS cancellation email in AWS mode).
- [ ] **Staff Dashboard (`/staff`):** Register or log in as `staff`. Toggle a room's availability and update a booking status (`Confirmed` &rarr; `Checked-In`).
- [ ] **Admin Dashboard (`/admin`):** Register or log in as `admin`. Add a new room, verify it appears on `/rooms`, delete a room, and check users/bookings totals.
- [ ] **Role Access Control:** Verify a `guest` user cannot open `/staff` or `/admin` (redirected with permission alert).
