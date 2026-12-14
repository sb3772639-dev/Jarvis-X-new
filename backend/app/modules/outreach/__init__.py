"""Client finder + outreach — leads dhundho, AI proposal likho, approval se bhejo.

Honesty rules:
- Missing API keys -> `not_configured` + exact hint (never invented leads).
- Proposal text is AI-drafted but ALWAYS approval-gated before any email.
- No fake emails: addresses come from Hunter/Places or the user's own CRM.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any

import httpx

from app.core.config import settings
from app.modules.ai.providers import complete_with_fallback

logger = logging.getLogger(__name__)

HINTS = {
    "places": "Set GOOGLE_PLACES_API_KEY in backend/.env (Google Cloud "
              "console → Places API → API key; monthly free credit).",
    "hunter": "Set HUNTER_API_KEY in backend/.env (hunter.io → free plan "
              "50 searches/month).",
}


def finder_status() -> dict[str, dict[str, Any]]:
    """Which finder providers have keys — for the UI banner."""
    return {
        "places": {"configured": bool(settings.google_places_api_key),
                   "hint": HINTS["places"]},
        "hunter": {"configured": bool(settings.hunter_api_key),
                   "hint": HINTS["hunter"]},
    }


def _looks_like_domain(q: str) -> bool:
    return bool(re.match(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$",
                         q.strip().lower()))


def _domain_of(url: str) -> str:
    return re.sub(r"^https?://(www\.)?", "", url.strip()).split("/")[0].lower()


async def _hunter_domain(domain: str, limit: int = 5) -> dict:
    """Work emails for a domain (1 Hunter credit per call)."""
    if not settings.hunter_api_key:
        return {"results": [], "notes": [HINTS["hunter"]]}
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            r = await client.get(
                "https://api.hunter.io/v2/domain-search",
                params={"domain": domain, "api_key": settings.hunter_api_key,
                        "limit": limit})
        data = r.json()
        if r.status_code != 200:
            msg = str((data.get("errors") or r.text))[:200]
            return {"results": [], "notes": [f"Hunter API: {msg}"]}
        emails = ((data.get("data") or {}).get("emails")) or []
        results = []
        for e in emails[:limit]:
            addr = str(e.get("value") or "")
            if not addr:
                continue
            results.append({
                "name": " ".join(x for x in (str(e.get("first_name") or ""),
                                             str(e.get("last_name") or "")) if x),
                "company": domain,
                "email": addr,
                "phone": "",
                "title": str(e.get("position") or ""),
                "website": f"https://{domain}",
                "source": "hunter",
            })
        return {"results": results, "notes": []}
    except (httpx.HTTPError, ValueError) as exc:
        return {"results": [], "notes": [f"Hunter unreachable: {exc}"]}


async def _places_search(query: str, location: str, limit: int) -> dict:
    """Businesses by free text (name/address/phone/website)."""
    if not settings.google_places_api_key:
        return {"results": [], "notes": [HINTS["places"]]}
    text = f"{query} {location}".strip()
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            r = await client.post(
                "https://places.googleapis.com/v1/places:searchText",
                json={"textQuery": text, "maxResultCount": min(limit, 10)},
                headers={
                    "X-Goog-Api-Key": settings.google_places_api_key,
                    "X-Goog-FieldMask": "places.displayName,places.formattedAddress,"
                                         "places.nationalPhoneNumber,places.websiteUri",
                })
        data = r.json()
        if r.status_code != 200:
            msg = str(data.get("error", {}).get("message") or r.text)[:250]
            return {"results": [], "notes": [f"Places API: {msg}"]}
        out = []
        for p in data.get("places", [])[:limit]:
            out.append({
                "name": (p.get("displayName") or {}).get("text", ""),
                "company": "",
                "email": "",
                "phone": p.get("nationalPhoneNumber") or "",
                "title": "",
                "website": p.get("websiteUri") or "",
                "address": p.get("formattedAddress") or "",
                "source": "google_places",
            })
        return {"results": out, "notes": []}
    except (httpx.HTTPError, ValueError) as exc:
        return {"results": [], "notes": [f"Places unreachable: {exc}"]}


async def find_clients(query: str, location: str = "",
                       limit: int = 5) -> dict:
    """Find potential client businesses.

    - domain query  -> Hunter emails for that domain
    - free text     -> Google Places businesses, then Hunter enrich (emails)
    Returns {status: ok|empty|not_configured, results, notes}.
    """
    q = (query or "").strip()
    if not q:
        return {"status": "empty", "results": [], "notes": ["Query khaali hai."]}

    if _looks_like_domain(q):
        out = await _hunter_domain(q, limit)
        results, notes = out["results"], out["notes"]
        status = ("ok" if results else
                  "not_configured" if not settings.hunter_api_key else "empty")
        return {"status": status, "results": results, "notes": notes}

    if not settings.google_places_api_key:
        return {"status": "not_configured", "results": [],
                "notes": [HINTS["places"],
                          "Ya seedha domain search karein (misal: "
                          "example.com) agar HUNTER_API_KEY ho."]}

    places = await _places_search(q, location, limit)
    results, notes = places["results"], places["notes"]

    # Email enrichment via Hunter (max 5 credits per search)
    if settings.hunter_api_key:
        for r in results[:5]:
            site = r.get("website") or ""
            if not site:
                continue
            dom = _domain_of(site)
            if not dom or "." not in dom:
                continue
            emails = await _hunter_domain(dom, limit=1)
            if emails["results"]:
                r["email"] = emails["results"][0]["email"]
                r["source"] = "places+hunter"
                r["title"] = emails["results"][0].get("title") or ""

    status = "ok" if results else "empty"
    return {"status": status, "results": results, "notes": notes}


_PROPOSAL_PROMPT = """You are writing ONE cold outreach email for a business.
From: {sender}
To: {lead} at {company}
Offer: {offer}
Rules:
- {lang}
- Subject under 60 characters; body under 120 words; friendly, professional.
- No fake statistics, no fake urgency, no invented claims.
- End with ONE clear call to action (a short call or reply).
- Output ONLY this JSON: {{"subject": "...", "body": "..."}}"""


def _fallback_proposal(lead: str, company: str, offer: str, sender: str,
                       language: str) -> dict:
    if language == "roman_ur":
        subject = f"{offer} — aapke liye ek behtar tajurba"
        body = (f"Assalam-o-Alaikum {lead},\n\n"
                f"Main {sender} se bol raha hoon. Ham aapki company ke liye "
                f"{offer} ka behtar hal le kar aaye hain.\n\n"
                f"Kya hum 15 minute ki choti si call kar sakte hain? "
                f"Aap ka time batayein.\n\nShukriya,\n{sender}")
    else:
        subject = f"{offer} — a better experience for {company or 'you'}"
        body = (f"Hi {lead},\n\nThis is {sender}. We help businesses like "
                f"{company or 'yours'} with {offer}.\n\nCould we take 15 "
                f"minutes this week for a short call? Let me know what suits "
                f"you.\n\nThanks,\n{sender}")
    return {"subject": subject[:100], "body": body}


async def draft_proposal(*, lead_name: str, company: str, offer: str,
                         sender: str, language: str = "en") -> dict:
    """AI-drafted outreach email — draft ONLY, sending stays approval-gated."""
    lang = ("Write the body in Roman Urdu (Urdu words, English letters)."
            if language == "roman_ur" else "Write the body in English.")
    messages = [{"role": "user", "content": _PROPOSAL_PROMPT.format(
        sender=sender[:200], lead=lead_name[:200], company=company[:200],
        offer=offer[:500], lang=lang)}]
    try:
        result = await complete_with_fallback(
            messages, temperature=0.7, max_tokens=400, timeout=120.0)
        if not result.fallback and (result.text or "").strip():
            text = result.text.strip()
            start, end = text.find("{"), text.rfind("}")
            if start != -1 and end > start:
                pkg = json.loads(text[start:end + 1])
                subject = str(pkg.get("subject") or "").strip()
                body = str(pkg.get("body") or "").strip()
                if subject and body:
                    # Language safety net: qwen2.5:3b ne live Urdu/Persian
                    # script me proposal likha tha Roman Urdu ki jagah.
                    from app.modules.ai.language import (
                        ensure_language,
                        needs_language_fix,
                    )

                    if needs_language_fix(body, language) or \
                            needs_language_fix(subject, language):
                        fixed_body = (await ensure_language(body, language)
                                      if needs_language_fix(body, language)
                                      else body)
                        fixed_sub = (await ensure_language(subject, language)
                                     if needs_language_fix(subject, language)
                                     else subject)
                        if fixed_body and fixed_sub:
                            subject, body = fixed_sub, fixed_body
                        else:
                            logger.info(
                                "proposal wrong language, template fallback")
                            subject = body = ""
                    if subject and body:
                        return {"subject": subject[:100], "body": body[:3000],
                                "generated_by": result.provider}
    except Exception as exc:  # noqa: BLE001 — draft must never crash outreach
        logger.warning("proposal LLM failed (%s) — template fallback", exc)
    fb = _fallback_proposal(lead_name, company, offer, sender, language)
    fb["generated_by"] = "template_fallback"
    return fb
