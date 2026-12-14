# Social Media Posting — caption + hashtags → approval → publish

> Jarvis post likhta hai (AI caption + trending-style hashtags), **approval
> ke baad hi publish hota hai**. Bina credentials ke platform par post
> `not_configured` dikhta hai — **kabhi fake "published" nahi**.

## Flow

1. **Create** — Dashboard → *Social Media* (ya voice/agent: *"facebook post
   banao …"*). Topic do; AI caption + 8 hashtags likhta hai (ya apna caption
   khud likh sakte ho).
2. **Approval** — post `pending_approval` hota hai. Approvals Center se
   *Approve* karo (ya card ke "Approve & Publish" button se).
3. **Publish** — approve karte hi post chal jati hai; per-platform result
   (published / not_configured / failed) card par dikhta hai. `failed` ya
   `not_configured` par "Publish / Retry" se dobara chala sakte hain.

## Platforms & credentials (backend/.env)

| Platform | Kya chahiye | Kaise milta hai |
|----------|-------------|-----------------|
| **Facebook** | `FACEBOOK_PAGE_ID`, `FACEBOOK_PAGE_TOKEN` | [developers.facebook.com](https://developers.facebook.com) → app banao → Pages API → Page access token (never-expiring) |
| **Instagram** | `INSTAGRAM_USER_ID`, `INSTAGRAM_ACCESS_TOKEN` + post ka **public image URL** | Meta app → Instagram Graph API → business account connect |
| **X (Twitter)** | `X_BEARER_TOKEN` | [developer.x.com](https://developer.x.com) → project → OAuth2 user context bearer token |
| **LinkedIn** | `LINKEDIN_ACCESS_TOKEN` (+ optional `LINKEDIN_AUTHOR_URN`) | [developer.linkedin.com](https://developer.linkedin.com) → app → OAuth2 `w_member_social` scope; URN khud resolve hota hai (`/v2/userinfo`), warna `urn:li:person:...` daalein |

- Instagram **text-only post support nahi karta** (Graph API hamesha media
  mangta hai) — isliye create karte waqt **Image URL** do.
- `.env` me keys daal kar **backend restart** karein.
- Status hamesha Dashboard → Social Media ke top banner par dikhta hai.

## Permissions

- `social.create` — employee+ (post draft banane ke liye)
- `social.publish` — manager+ (approved post publish/retry)
- `approval.decide` — approval dene ke liye (manager+)

## Voice se

> *"Facebook post banao — hamari nayi service launch ho rahi hai"*

Jarvis caption + hashtags likhega aur bolega: *"Post ka draft taiyar hai —
caption aur hashtags ke saath. Approvals Center me manzoori ka intezaar
hai."* Manzoori ke baad publish apne aap.

## Tests

`backend/tests/test_social.py` — 18 tests (caption parsing, honest status,
create → approve → publish, rejection, regenerate, platform hints).
