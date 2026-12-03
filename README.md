# Commonroom

Commonroom is a resource-sharing web application for one community. It uses Python, Django, and SQLite. The server renders the site, and the demo catalog photography is bundled locally.

## Run locally

Use Python 3.12 or later. From the directory containing `manage.py`:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py seed_demo
.\.venv\Scripts\python.exe manage.py runserver
```

On macOS or Linux, use `.venv/bin/python` in place of `.\.venv\Scripts\python.exe`.

Open [Commonroom](http://127.0.0.1:8000/). The demo accounts are `demo_maya` and `demo_ravi`. Both use the local-only example password `Commonroom-Demo-2026!`. Use two separate browser sessions to try the owner and requester views.

For a fresh community, skip `seed_demo`. Create a moderator account using the normal sign-up form, then run `python manage.py grant_moderator USERNAME`. Sign in with that account and create public meeting points under **Moderation**. The two demo points are examples.

## Sharing workflows

| Type | What happens |
| --- | --- |
| Reusable | The owner supplies care and return instructions and offers public meeting points. The requester chooses pickup and return points. The owner approves and uploads a condition photo. The requester reviews it before checkout. The owner checks the item back in, releasing inventory. Both can then rate each other once. |
| Single-use | The requester chooses an offered public pickup point. Approval reserves the requested units. Confirming collection deducts them from stock. |
| Subscription | The requester accepts the owner’s fair-use terms. Approval reserves a slot. The owner confirms when permitted access starts and ends. Completing the exchange releases the slot. |

A request records the selected locations or accepted terms. Approval confirms that agreement. The owner and requester can read the agreement and see timestamped events. The leaderboard counts one completed share per exchange for the owner. Active loans and subscriptions show their due dates. Owners confirm actual returns or end of access before capacity is released. Subscription providers manage their own invitations and access permissions.

Members sign up with a name, locality, username, and gender choice. They can choose “Prefer not to say.” Public screens use the member’s first name and the resource’s general location. The account form collects self-reported details. Only exchange participants can view the condition photo. Valid images are resized and re-encoded before being stored in SQLite.

Owners can upload an optional listing photo as a JPEG, PNG, or WebP file up to 8 MB. Listed photos appear in the public catalog and on the detail page. Owners can replace or remove the photo from Edit listing.

## Moderation

Sign in as a moderator to see **Moderation** in the top navigation. Commonroom has screens for creating, editing, retiring, and reactivating meeting points, suspending and reactivating member accounts, hiding and restoring listings, and reviewing member reports. Privileged accounts are protected from suspension through the moderation screens. Staff accounts use the moderation tools, while regular member accounts list resources, exchange requests, and submit reports. Close a member’s open exchanges before granting the moderation role.

Members can use **Report a problem** below a public listing to report the listing or its owner. Report details and reporter identities are visible only to authorized staff. Staff can review, dismiss, or hide a reported listing from the queue. Suspending a member disables access and hides the member’s listings until reactivation. Exchange history is preserved.

## Developer admin

Only the designated active developer superuser can access Django admin at `/admin/`. Set it up with `python manage.py createsuperuser --username commonroom_developer`. The `COMMONROOM_DEVELOPER_USERNAME` environment variable can designate a different username. The name alone grants no permissions. The account must also be active, staff, and a superuser.

## Verification

```text
python manage.py check
python manage.py test
```

## Configuration

The SQLite database defaults to `db.sqlite3`. Override it with `COMMONROOM_DB`. The default timezone is Asia/Kolkata and can be changed with `DJANGO_TIME_ZONE`. For a hosted deployment, use HTTPS, set `DJANGO_DEBUG=0`, provide a strong `DJANGO_SECRET_KEY`, and configure `DJANGO_ALLOWED_HOSTS`. Run `collectstatic` and use a production WSGI server. Back up the SQLite database, which contains listing photos and private exchange photos.

## Demo images

Seven local WebP assets are in `sharing/static/sharing/`. They were produced with the built-in image generation tool using two prompts.

- Hero prompt: Photorealistic natural editorial still life for a neighborhood resource sharing website. Wide landscape 3:2. On a single pale sage-green tabletop and seamless sage studio background, an art directed group of everyday lending objects on the RIGHT half of the frame: yellow cordless drill, canvas gardening gloves beside a terra cotta plant pot, a sage canvas bag and a neatly stacked couple of books. Left half mostly quiet sage background, composition with good breathing room and soft outdoor light from top left, subtle shadows, tactile charming and contemporary, sophisticated restrained mustard yellow, fern green and cream palette. No people, no letters, no logos, no watermark.
- Catalog prompt: A single clean 3 columns by 2 rows photo contact sheet, exact equal-width and equal-height rectangular cells, no margins, no gutters, no borders, each tile a different photorealistic close-up product editorial still life photo. Canvas landscape 3:2. Top left: mustard yellow cordless drill on beige wooden workbench. Top center: two dusty seed envelopes with seeds on dark soil and sand colored fabric, no lettering. Top right: headphones resting on a stack of books against warm taupe. Bottom left: black mirrorless camera on muted lavender background. Bottom center: white and charcoal scientific calculator on cool green background. Bottom right: hand gardening trowel with mint green handle and canvas gloves by a sage green terra-cotta pot. Keep all main objects centered in their own cells with breathing space. Contemporary natural catalog photographs, soft daylight, subtly textured, no legible words, no watermark, no logos.
