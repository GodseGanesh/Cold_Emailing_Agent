"""One-time Gmail login: python -m scripts.gmail_auth"""
from app.services.gmail.gmail_client import authorize

if __name__ == "__main__":
    authorize(interactive=True)
    print("Gmail authorised; token saved.")
