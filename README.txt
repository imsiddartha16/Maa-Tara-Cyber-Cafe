MAA TARA CYBER CAFE — RENDER FREE DEPLOYMENT PACKAGE

WHAT THIS PACKAGE DOES
- Keeps the existing Flask customer/admin app and its three service categories.
- BW Printout ₹5/page; Colour Printout ₹10/page.
- Photo / ID Scan: BW ₹5 or Colour ₹10, with best-effort OpenCV auto-crop for JPG/JPEG/PNG.
- Customer and admin pages refresh every 5 seconds (paused while a form is being edited).
- Each order expires independently 30 minutes after it was created. The cleanup loop checks every 5 seconds and removes the associated uploaded file.
- Adds Gunicorn, a Render Blueprint (render.yaml), a health endpoint, and generated deployment secrets.

IMPORTANT FREE-HOSTING LIMITATIONS
Render Free web services spin down after 15 minutes without inbound traffic and take about one minute to wake. Their filesystem is ephemeral: local SQLite data and uploaded files are lost when the service spins down, restarts, or redeploys. This means an order/file may disappear BEFORE its 30-minute expiry, and orders are not durable on this free setup. Render Free Postgres is not a permanent workaround because it expires after 30 days. Use this package for a trial/demo, not as a reliable live order system.
Official limits: https://render.com/docs/free

HOW TO DEPLOY (USER ACTION REQUIRED)
1. Extract this ZIP on your Windows PC.
2. Create/sign in to GitHub: https://github.com/
3. Create a NEW private repository named ip-print-ordering-app.
4. Upload the CONTENTS of the IP_Print_Ordering_App folder to the repository root (app.py, templates/, static/, requirements.txt, render.yaml, Procfile, README.txt). Do not upload ip_orders.db or uploads/ if you have any customer data.
5. Sign in to Render: https://render.com/ and choose New > Blueprint.
6. Connect GitHub and select the repository. Render will read render.yaml. Choose the Free plan if prompted and apply.
7. After deploy, open the service's Settings > Environment. Render generates IP_SECRET_KEY and two admin passwords from render.yaml. Copy the two admin passwords privately and keep them safe. Do not post them in chat.
8. In Render Settings > Custom Domains / or service URL, check whether maa-tara-cyber-cafe.onrender.com is available. The exact hostname is only assigned if Render allows it.
9. Open the public URL on a phone using mobile data (Wi-Fi turned off) to test.

ADMIN LOGIN
Usernames: pijush and siddhartha. Passwords are generated as ADMIN_PASSWORD_PIJUSH and ADMIN_PASSWORD_SIDDHARTHA in Render environment settings. If you change these after the first database initialization, the existing password hashes will not automatically change. For a fresh deploy, set the env values before first start.

CRITICAL REMAINING WORK
- This ZIP does NOT deploy itself. You must connect a GitHub repository and authorize Render. I cannot sign into your accounts or accept paid terms on your behalf.
- The current SQLite database and uploads directory are local to the app and ephemeral on Render Free. A production version needs durable external PostgreSQL and object storage.
- The current print action runs on the server where Flask is running. It cannot print to the Brother printer at your shop after cloud deployment. A separate authenticated Windows Print Agent must be developed and installed on the shop PC.
- Paytm automatic payment verification is not included.
- Photo auto-crop is best-effort only; PDF auto-crop is not supported.
- Existing default local credentials are unsafe for public hosting. Use the generated Render environment passwords.

LOCAL WINDOWS TEST
Run run_windows.bat, then open http://127.0.0.1:5000. The local starter credentials are pijush / ChangeMe123! and siddhartha / ChangeMe123!; change these before any public use.
