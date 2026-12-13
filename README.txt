QUNTA BANGLA HUB — UPDATED PROJECT
==================================

This ZIP updates the supplied Qunta Bangla Hub source in-place. Existing bot
identity and SQLite data are preserved; the category migration adds metadata
columns only and does not delete existing users, videos, likes, favorites,
reports, captions, or categories.

CATEGORY UPDATE
---------------
- Category chips are a single horizontal row (no wrapping / no second line).
- Swipe/scroll horizontally on mobile to see more categories.
- Admin can add multiple categories, rename, enable/disable, reorder with up/down,
  and delete a category.
- Disabled categories are hidden from the Mini App. Their videos remain stored.
- Deleting a category follows the existing behavior: its videos are moved to
  uncategorized and its category captions are deleted.
- Category chips default to ON for existing installs unless the admin previously
  saved a different setting. Admin can still toggle them in Settings.

FEATURES PRESENT IN THE PROVIDED SOURCE
---------------------------------------
- Telegram /start, CAPTCHA, force-join verification, referral rewards.
- Password-protected admin panel with lockout and lock button.
- Video upload, category assignment, Shorts upload, bulk upload.
- Video listing, caption edit, hide/show, delete.
- Global/category captions.
- 20 theme palettes; theme selection is global.
- Ads: direct links, HTML/JS snippets, Monetag snippets; ad unlock and coin unlock.
- User lookup, coin adjustment, ban/unban, broadcast.
- Clone bots, auto-post targets, storage bot settings.
- Force-join management, report review, report-triggered CAPTCHA.
- Direct video group/channel delivery and image + external video-link delivery.
- Mini App Home, search, Favorites, Shorts/Reels, Likes, video reports, Profile,
  language preference, referral link, watch history.
- HTTP byte-range media forwarding where upstream and host support it.

NOT INCLUDED / LIMITATIONS
--------------------------
- User-to-user private chat/inbox is NOT implemented in this package.
- Language preference storage exists for Bengali, English, Hindi, Arabic and
  Urdu, but all UI and bot strings are NOT fully translated into all languages.
- Theme selection exists for 20 palettes, but there is no full preview gallery.
- 120 FPS cannot be guaranteed by a web app; rendering depends on device,
  Telegram WebView, video, network, and browser scheduling.
- Telegram forwarding only saves media when sent to the bot in the admin upload
  flow after unlocking the admin panel and selecting a category/Shorts mode.
- Real-world delivery, BotFather setup, permissions, ads, and hosting require
  testing with the owner's own credentials and deployment.

INSTALL / RUN
-------------
1. Extract the ZIP.
2. Use Python 3.11 or 3.12 for predictable hosting compatibility.
3. Install: pip install -r requirements.txt
4. Copy .env.example to .env and set BOT_TOKEN, ADMIN_CHAT_ID,
   ADMIN_PASSWORD, and public HTTPS WEBAPP_URL.
5. Run: python bot.py
6. Keep vhub.db on persistent storage. Do not delete it when updating.
7. Configure the Mini App URL in BotFather and give the bot required permissions.

SECURITY
--------
Never share BOT_TOKEN, FILE_BOT_TOKEN, ADMIN_PASSWORD, or the database publicly.
Back up vhub.db before deployment. This source has not been live-tested with a
real Telegram token or hosting provider.
