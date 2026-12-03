"""Reusable presentation for the travel catalogue."""

from base64 import b64encode
from functools import lru_cache
from hashlib import sha256
from html import escape
from pathlib import Path

import streamlit as st

from frontend.api import rating_text

ASSETS = Path(__file__).with_name("assets")
CITY_PHOTOS = {
    "porto": ("porto", "Porto · Ribeira and the Dom Luís I Bridge"),
    "lisboa": ("lisboa", "Lisboa · Alfama"),
    "coimbra": ("coimbra", "Coimbra · University of Coimbra"),
    "funchal": ("funchal", "Funchal · Madeira mountains"),
    "ponta delgada": ("azores", "Ponta Delgada · Portas da Cidade"),
    "braga": ("braga", "Braga · Bom Jesus do Monte"),
    "faro": ("faro", "Faro · Old Town"),
    "aveiro": ("aveiro", "Aveiro · City canal"),
    "sintra": ("sintra", "Sintra · Pena Palace"),
    "évora": ("evora", "Évora · Roman Temple"),
}
CATEGORY_PHOTOS = {
    "praia": (("beach", "Praia do Camilo, Lagos"), ("beach2", "Praia do Camilo, Lagos")),
    "museu": (("museum", "Museu Nacional do Azulejo, Lisboa"),),
    "restaurante": (("food2", "Pastéis de nata, Lisboa"),),
    "monumento": (("braga", "Bom Jesus do Monte, Braga"), ("azores", "Portas da Cidade, Ponta Delgada"),
                  ("sintra", "Pena Palace, Sintra"), ("evora", "Roman Temple, Évora")),
    "miradouro": (("porto", "Ribeira, Porto"), ("lisboa", "Alfama, Lisboa"), ("funchal", "Madeira mountains")),
    "parque": (("nature", "Peneda-Gerês National Park"),),
}


@lru_cache(maxsize=32)
def image_url(key):
    photo = ASSETS / f"{key}.webp"
    if not photo.is_file():
        return None
    return "data:image/webp;base64," + b64encode(photo.read_bytes()).decode("ascii")


def city_photo(name):
    city = name.partition(" · ")[0].strip().casefold()
    return CITY_PHOTOS.get(city)


def category_photo(name, identifier=None, destination_name=None):
    normalized = (name or "").casefold()
    aliases = {"beach": "praia", "museum": "museu", "restaurant": "restaurante",
               "monument": "monumento", "viewpoint": "miradouro", "park": "parque"}
    slug = aliases.get(normalized, normalized)
    photos = tuple(photo for photo in CATEGORY_PHOTOS.get(slug, ())
                   if (ASSETS / f"{photo[0]}.webp").is_file())
    if not photos:
        return None
    city = city_photo(destination_name or "")
    local = next((photo for photo in photos if city and photo[0] == city[0]), None)
    if local:
        return local[0], f"Category inspiration · {local[1]}"
    index = int.from_bytes(sha256(str(identifier).encode()).digest()[:8], "big") % len(photos) if identifier else 0
    key, label = photos[index]
    return key, f"Category inspiration · {label}"


def photo_markup(photo, fallback, *, wide=False):
    url = image_url(photo[0]) if photo else None
    css = "travel-photo wide" if wide else "travel-photo"
    if url:
        label = escape(photo[1], quote=True)
        return f'<figure class="{css}"><img src="{url}" alt="{label}"><figcaption>{label}</figcaption></figure>'
    return (
        f'<div class="{css} travel-placeholder">'
        f'<span>{escape(fallback)}</span></div>'
    )


def photograph(photo, fallback, *, wide=False):
    st.html(photo_markup(photo, fallback, wide=wide))


def hero():
    url = image_url("porto")
    picture = f'<img src="{url}" alt="Porto’s Ribeira district by the Douro river">' if url else ""
    credit = '<span class="travel-hero-credit">Porto · Ribeira</span>' if url else ""
    st.html(f'''
        <section class="travel-hero">
          {picture}
          <div class="travel-hero-copy">
            <p>Discover Portugal</p>
            <h1>Find your next unforgettable place.</h1>
            <div>Discover beautiful destinations, hidden gems and experiences made for you.</div>
          </div>
          {credit}
        </section>
    ''')


def destination_card(name, region, average=None, count=0):
    photograph(city_photo(name), region)
    st.subheader(name)
    st.caption(f"{region} · {rating_text(average, count)}")


def destination_hero(item):
    photo = city_photo(item.name)
    url = image_url(photo[0]) if photo else None
    picture = f'<img src="{url}" alt="{escape(photo[1], quote=True)}">' if url else ""
    credit = f'<span class="destination-credit">{escape(photo[1])}</span>' if url else ""
    st.html(f'''
        <div class="destination-hero">
            {picture}
            <div class="destination-heading">
                <p>{escape(item.region)} · {escape(item.country_code)}</p>
                <h1>{escape(item.name)}</h1>
            </div>
            {credit}
        </div>
    ''')


def rating_stars(score):
    width = max(0, min(100, float(score) * 20))
    return f'<span class="destination-stars" style="--star-fill:{width:.2f}%" aria-hidden="true">★★★★★</span>'


def destination_overview(item):
    if item.rating_count and item.rating_average is not None:
        reviews = "review" if item.rating_count == 1 else "reviews"
        rating = (f'{rating_stars(item.rating_average)}'
                  f'<strong>{item.rating_average:.2f} <span>/ 5</span></strong>'
                  f'<span>{item.rating_count} {reviews}</span>')
    else:
        rating = '<strong>No ratings yet</strong>'
    location = f'{item.lat:.5f}, {item.lon:.5f}' if item.lat is not None and item.lon is not None else "Unavailable"
    description = escape(item.description or "No description available.")
    st.html(f'''
        <section class="destination-overview" aria-labelledby="destination-overview-heading">
            <div class="destination-story">
                <h2 id="destination-overview-heading">Overview</h2>
                <p>{description}</p>
                <div class="destination-tags">
                    <span><span aria-hidden="true">⌖</span> {escape(item.region)} · {escape(item.country_code)}</span>
                    <span>Coordinates <strong>{location}</strong></span>
                </div>
            </div>
            <div class="destination-score">
                <span>Visitor rating</span>
                {rating}
            </div>
        </section>
    ''')


def destination_review_cards(reviews, authors):
    cards = []
    for review in reviews:
        name = authors.get(review.user_id, "Visitor") if review.user_id is not None else "Deleted user"
        initials = "".join(word[0].upper() for word in name.split()[:2])
        language = f" · {escape(review.language.upper())}" if review.language else ""
        cards.append(f'''
            <article class="destination-review">
                <div class="destination-review-header">
                    <span class="destination-avatar" aria-hidden="true">{escape(initials)}</span>
                    <div>
                        <strong>{escape(name)}</strong>
                        <p><time datetime="{review.created_at.date().isoformat()}">{review.created_at:%d %b %Y}</time>{language}</p>
                    </div>
                </div>
                <div class="destination-review-rating">{rating_stars(review.rating)} {review.rating} / 5</div>
                <p class="destination-review-comment">{escape(review.comment)}</p>
            </article>
        ''')
    st.html('<div class="destination-review-grid">' + "".join(cards) + '</div>')
