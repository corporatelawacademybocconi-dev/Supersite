from collections import Counter
from datetime import datetime, timezone
import hmac
import re
import uuid
import hashlib

# pyrefly: ignore [missing-import]
from flask import (
    Flask, Response, abort, flash, redirect, render_template, request, session, url_for
)
import httpx
from supabase import create_client, ClientOptions

# pyrefly: ignore [missing-import]
from config import Config
# pyrefly: ignore [missing-import]
from werkzeug.utils import secure_filename

app = Flask(__name__)
app.config.from_object(Config)
app.secret_key = app.config["SECRET_KEY"]

supabase = create_client(
    app.config["SUPABASE_URL"],
    app.config["SUPABASE_SERVICE_ROLE_KEY"],
    options=ClientOptions(
        postgrest_client_timeout=10,
        storage_client_timeout=20,
        schema="public",
    ),
)

# Force PostgREST onto HTTP/1.1.
supabase.postgrest.session = httpx.Client(
    http2=False,
    timeout=httpx.Timeout(10.0),
    limits=httpx.Limits(
        max_connections=20,
        max_keepalive_connections=10,
        keepalive_expiry=5.0,
    ),
    headers={
        "apikey": app.config["SUPABASE_SERVICE_ROLE_KEY"],
        "Authorization": f"Bearer {app.config['SUPABASE_SERVICE_ROLE_KEY']}",
    },
)
def upload_article_image(file):
    if not file or file.filename == "":
        return None

    filename = secure_filename(file.filename)
    unique_filename = f"articles/{uuid.uuid4()}-{filename}"

    file_bytes = file.read()

    supabase.storage.from_("media").upload(
        unique_filename,
        file_bytes,
    )
    return (
        f"{app.config['SUPABASE_URL']}"
        f"/storage/v1/object/public/media/{unique_filename}"
    )

MAX_PDF_SIZE = 10 * 1024 * 1024  # 10 MB

def upload_article_pdf(file):
    if not file or file.filename == "":
        return None

    filename = secure_filename(file.filename)

    if not filename.lower().endswith(".pdf"):
        raise ValueError("Only PDF files are allowed.")

    file_bytes = file.read()

    if len(file_bytes) > MAX_PDF_SIZE:
        raise ValueError("PDF must be 10 MB or smaller.")

    if not file_bytes.startswith(b"%PDF-"):
        raise ValueError("The uploaded file is not a valid PDF.")

    unique_filename = f"articles/{uuid.uuid4()}-{filename}"

    supabase.storage.from_("article-pdf").upload(
    unique_filename,
    file_bytes,
    file_options={
        "content-type": "application/pdf"
    }
)
    return (
        f"{app.config['SUPABASE_URL']}"
        f"/storage/v1/object/public/article-pdf/{unique_filename}"
    )

def calculate_reading_time(html_content):
    if not html_content:
        return 1
    text = re.sub(r'<[^>]+>', ' ', html_content)  # strip any HTML tags
    word_count = len(text.split())
    minutes = max(1, round(word_count / 200))  # ~200 wpm, rounded, min 1
    return minutes

app.jinja_env.filters["reading_time"] = calculate_reading_time


def slugify(value):
    value = (value or "").strip().lower()
    value = re.sub(r"[^a-z0-9]+", "-", value)
    return value.strip("-")

def generate_unique_slug(table_name, title, exclude_id=None):
    base_slug = slugify(title)
    slug = base_slug
    counter = 2

    while True:
        query = (
            supabase
            .table(table_name)
            .select("id")
            .eq("slug", slug)
        )

        if exclude_id is not None:
            query = query.neq("id", exclude_id)

        response = query.limit(1).execute()

        if not response.data:
            return slug

        slug = f"{base_slug}-{counter}"
        counter += 1

def upload_event_image(file):
    if not file or file.filename == "":
        return None
    filename = secure_filename(file.filename)
    unique_filename = f"events/{uuid.uuid4()}-{filename}"
    file_bytes = file.read()
    supabase.storage.from_("media").upload(unique_filename, file_bytes)
    return (
        f"{app.config['SUPABASE_URL']}"
        f"/storage/v1/object/public/media/{unique_filename}"
    )

def upload_person_image(file):
    if not file or file.filename == "":
        return None
    filename = secure_filename(file.filename)
    unique_filename = f"people/{uuid.uuid4()}-{filename}"
    file_bytes = file.read()
    supabase.storage.from_("media").upload(unique_filename, file_bytes)
    return (
        f"{app.config['SUPABASE_URL']}"
        f"/storage/v1/object/public/media/{unique_filename}"
    )

@app.route("/sitemap.xml")
def sitemap():
    articles_response = (
        supabase
        .table("articles")
        .select("slug, published_at")
        .eq("status", "published")
        .execute()
    )

    articles = articles_response.data or []

    pages = [
        "/",
        "/about",
        "/our-work",
        "/our-work/articles",
        "/our-work/events",
        "/our-work/journal",
        "/our-work/moot-court",
        "/our-work/podcast",
        "/networking",
        "/contact",
        "/people",
    ]

    base_url = "https://corporatelawacademy.net"

    xml = ['<?xml version="1.0" encoding="UTF-8"?>']
    xml.append(
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
    )

    for page in pages:
        xml.append(
            f"<url><loc>{base_url}{page}</loc></url>"
        )

    for article in articles:
        slug = article.get("slug")

        if not slug:
            continue

        xml.append("<url>")
        xml.append(
            f"<loc>{base_url}/our-work/articles/{slug}</loc>"
        )

        published_at = article.get("published_at")

        if published_at:
            xml.append(
                f"<lastmod>{published_at[:10]}</lastmod>"
            )

        xml.append("</url>")

    xml.append("</urlset>")

    return Response(
        "\n".join(xml),
        mimetype="application/xml"
    )

@app.route("/robots.txt")
def robots():
    return Response(
        "User-agent: *\n"
        "Allow: /\n"
        "Disallow: /reserved-area\n"
        "Disallow: /reserved-area-login\n"
        "Sitemap: https://corporatelawacademy.net/sitemap.xml\n",
        mimetype="text/plain"
    )

@app.route("/reserved-area/articles/<article_id>/delete", methods=["POST"])
def admin_delete_article(article_id):
    if not session.get("reserved_access"):
        return redirect(url_for("reserved_area_login"))
    supabase.table("articles").delete().eq("id", article_id).execute()
    return redirect(url_for("admin_articles"))

@app.route("/reserved-area-login", methods=["GET", "POST"])
def reserved_area_login():

    if request.method == "POST":

        password = request.form.get("password")

        if hmac.compare_digest(password or "", app.config["ADMIN_PASSWORD"]):
            session["reserved_access"] = True
            return redirect(url_for("reserved_area"))

    return render_template("admin/login.html")

@app.route("/reserved-area")
def reserved_area():

    if not session.get("reserved_access"):
        return redirect(url_for("reserved_area_login"))

    articles_response = supabase.table("articles").select("*, author:people!articles_author_id_fkey(name)").execute()
    all_articles = articles_response.data or []

    total_articles = len(all_articles)
    total_published = len([a for a in all_articles if a.get("status") == "published"])
    total_drafts = len([a for a in all_articles if a.get("status") == "draft"])
    total_views = sum(a.get("views") or 0 for a in all_articles)
    most_viewed = max(all_articles, key=lambda a: a.get("views") or 0) if all_articles else None

    # Most active author by article count
    author_counts = Counter(
        a["author"]["name"] for a in all_articles if a.get("author")
    )
    most_active_author = author_counts.most_common(1)[0] if author_counts else None

    return render_template(
        "admin/dashboard.html",
        total_articles=total_articles,
        total_published=total_published,
        total_drafts=total_drafts,
        total_views=total_views,
        most_viewed=most_viewed,
        most_active_author=most_active_author
    )

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("home"))

@app.route("/")
def home():
    return render_template("index.html")


@app.route("/about")
def about():
    leadership_response = (
        supabase
        .table("people")
        .select("*")
        .eq("is_team_member", True)
        .eq("division", "leadership")
        .order("name")
        .execute()
    )

    heads_response = (
        supabase
        .table("people")
        .select("*")
        .eq("is_team_member", True)
        .eq("division", "heads")
        .order("name")
        .execute()
    )

    past_presidents_response = (
    supabase
    .table("people")
    .select("*")
    .eq("division", "past_president")
    .order("term_year", desc=True)
    .execute()
)

    return render_template(
        "about.html",
        leadership=leadership_response.data or [],
        heads=heads_response.data or [],
        past_presidents=past_presidents_response.data or []
    )

@app.route("/reserved-area/events")
def admin_events():

    if not session.get("reserved_access"):
        return redirect(url_for("reserved_area_login"))

    response = (
        supabase
        .table("events")
        .select("*")
        .order("start_datetime", desc=True)
        .execute()
    )

    events = response.data or []

    return render_template(
        "admin/events.html",
        events=events
    )
@app.route("/reserved-area/events/create", methods=["GET", "POST"])
def admin_create_event():

    if not session.get("reserved_access"):
        return redirect(url_for("reserved_area_login"))

    if request.method == "POST":

        title = request.form.get("title")
        slug = request.form.get("slug")
        description = request.form.get("description")
        location = request.form.get("location")
        start_datetime = request.form.get("start_datetime")

        supabase.table("events").insert({
            "title": title,
            "slug": slug,
            "description": description,
            "location": location,
            "start_datetime": start_datetime,
            "status": "published"
        }).execute()

        return redirect(url_for("admin_events"))

    return render_template("admin/create_event.html")

@app.route("/reserved-area/people")
def admin_people():

    if not session.get("reserved_access"):
        return redirect(url_for("reserved_area_login"))

    response = (
        supabase
        .table("people")
        .select("*")
        .order("name")
        .execute()
    )

    people = response.data or []

    return render_template(
        "admin/people.html",
        people=people
    )
@app.route("/reserved-area/people/create", methods=["GET", "POST"])
def admin_create_person():
    if not session.get("reserved_access"):
        return redirect(url_for("reserved_area_login"))

    if request.method == "POST":
        image = request.files.get("profile_image")
        profile_image_url = request.form.get("profile_image_url")

        if image and image.filename:
            profile_image_url = upload_person_image(image)

        name = request.form.get("name", "").strip()
        slug = request.form.get("slug", "").strip()

        if not slug:
            slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")

        person_data = {
            "name": name,
            "slug": slug,
            "role": request.form.get("role"),
            "bio": request.form.get("bio"),
            "linkedin_url": request.form.get("linkedin_url"),
            "profile_image_url": profile_image_url,
            "division": request.form.get("division") or None,
            "is_author": request.form.get("is_author") == "on",
            "is_team_member": request.form.get("is_team_member") == "on",
            "term_year": request.form.get("term_year", "").strip() or None,
        }

        supabase.table("people").insert(person_data).execute()

        return redirect(url_for("admin_people"))

    return render_template("admin/create_person.html")

@app.route("/reserved-area/people/<person_id>/edit", methods=["GET", "POST"])
def admin_edit_person(person_id):

    if not session.get("reserved_access"):
        return redirect(url_for("reserved_area_login"))

    if request.method == "POST":

        image = request.files.get("profile_image")
        profile_image_url = request.form.get("profile_image_url")
        if image and image.filename:
            profile_image_url = upload_person_image(image)

        supabase.table("people").update({
            "name": request.form.get("name"),
            "slug": request.form.get("slug"),
            "role": request.form.get("role"),
            "bio": request.form.get("bio"),
            "linkedin_url": request.form.get("linkedin_url"),
            "profile_image_url": profile_image_url,
            "division": request.form.get("division") or None ,
            "is_author": request.form.get("is_author") == "on",
            "is_team_member": request.form.get("is_team_member") == "on",
            "term_year": request.form.get("term_year", "").strip() or None,
        }).eq("id", person_id).execute()
        return redirect(url_for("admin_people"))

    response = (
        supabase
        .table("people")
        .select("*")
        .eq("id", person_id)
        .single()
        .execute()
    )

    person = response.data
    
    return render_template(
        "admin/edit_person.html",
        person=person
    )

@app.route("/reserved-area/articles")
def admin_articles():

    if not session.get("reserved_access"):
        return redirect(url_for("reserved_area_login"))

    response = (
        supabase
        .table("articles")
        .select("*, author:people!articles_author_id_fkey(*)")
        .order("created_at", desc=True)
        .execute()
    )

    articles = response.data or []

    return render_template(
        "admin/articles.html",
        articles=articles
    )

@app.route("/reserved-area/articles/create", methods=["GET", "POST"])
def admin_create_article():

    if not session.get("reserved_access"):
        return redirect(url_for("reserved_area_login"))

    authors_response = (
        supabase
        .table("people")
        .select("*")
        .eq("is_author", True)
        .order("name")
        .execute()
    )
    authors = authors_response.data or []

    if request.method == "POST":
        author_ids = [
            int(author_id)
            for author_id in request.form.getlist("author_ids")
        ]

        if not author_ids:
            flash("Select at least one author.", "error")
            return redirect(url_for("admin_create_article"))

        title = (request.form.get("title") or "").strip()
        slug = generate_unique_slug("articles", title)

        image = request.files.get("cover_image")
        cover_image_url = request.form.get("cover_image_url")

        if image and image.filename:
            cover_image_url = upload_article_image(image)

        pdf = request.files.get("article_pdf")
        pdf_url = None

        if pdf and pdf.filename:
            try:
                pdf_url = upload_article_pdf(pdf)
            except ValueError as error:
                return str(error), 400

        result = supabase.table("articles").insert({
            "title": title,
            "slug": slug,
            "excerpt": request.form.get("excerpt"),
            "content": request.form.get("content"),
            "source_language": request.form.get("source_language", "en"),
            "author_id": author_ids[0],
            "status": request.form.get("status"),
            "published_at": (
                datetime.now(timezone.utc).isoformat()
                if request.form.get("status") == "published"
                else None
            ),
            "cover_image_url": cover_image_url,
            "pdf_url": pdf_url,
            "is_featured": request.form.get("is_featured") == "on"
        }).execute()

        article_id = result.data[0]["id"]

        supabase.table("article_authors").insert([
            {
                "article_id": article_id,
                "person_id": author_id,
                "author_order": index
            }
            for index, author_id in enumerate(author_ids, start=1)
        ]).execute()

        tag_ids = request.form.getlist("tag_ids")

        if tag_ids:
            supabase.table("article_tags").insert([
                {
                    "article_id": article_id,
                    "tag_id": int(tag_id)
                }
                for tag_id in tag_ids
            ]).execute()

        return redirect(url_for("admin_articles"))

    tags_response = supabase.table("tags").select("*").order("name").execute()
    all_tags = tags_response.data or []

    return render_template(
        "admin/create_article.html",
        authors=authors,
        all_tags=all_tags
    )

@app.route("/reserved-area/articles/<article_id>/edit", methods=["GET", "POST"])
def admin_edit_article(article_id):
    if not session.get("reserved_access"):
        return redirect(url_for("reserved_area_login"))

    authors_response = (
        supabase
        .table("people")
        .select("*")
        .eq("is_author", True)
        .order("name")
        .execute()
    )
    authors = authors_response.data or []

    tags_response = (
        supabase
        .table("tags")
        .select("*")
        .order("name")
        .execute()
    )
    all_tags = tags_response.data or []

    if request.method == "POST":
        author_ids = [
            int(author_id)
            for author_id in request.form.getlist("author_ids")
        ]

        if not author_ids:
            flash("Select at least one author.", "error")
            return redirect(
                url_for("admin_edit_article", article_id=article_id)
            )

        image = request.files.get("cover_image")
        cover_image_url = request.form.get("cover_image_url")

        if image and image.filename:
            cover_image_url = upload_article_image(image)

        pdf = request.files.get("article_pdf")
        pdf_url = None

        if pdf and pdf.filename:
            try:
                pdf_url = upload_article_pdf(pdf)
            except ValueError as error:
                return str(error), 400

        article_data = {
            "title": request.form.get("title"),
            "excerpt": request.form.get("excerpt"),
            "content": request.form.get("content"),
            "source_language": request.form.get("source_language", "en"),
            # Temporary compatibility value until all queries use
            # the article_authors junction table.
            "author_id": author_ids[0],

            "status": request.form.get("status"),
            "published_at": (
                request.form.get("published_at")
                or (datetime.now(timezone.utc).isoformat() if request.form.get("status") == "published" else None)
            ),
            "cover_image_url": cover_image_url,
            "is_featured": request.form.get("is_featured") == "on"
        }

        if pdf_url:
            article_data["pdf_url"] = pdf_url

        supabase.table("articles").update(
            article_data
        ).eq(
            "id", article_id
        ).execute()

        # Replace existing author relationships.
        supabase.table("article_authors").delete().eq(
            "article_id", article_id
        ).execute()

        supabase.table("article_authors").insert([
            {
                "article_id": int(article_id),
                "person_id": author_id,
                "author_order": index
            }
            for index, author_id in enumerate(author_ids, start=1)
        ]).execute()

        # Replace existing tag relationships.
        supabase.table("article_tags").delete().eq(
            "article_id", article_id
        ).execute()

        tag_ids = request.form.getlist("tag_ids")

        if tag_ids:
            supabase.table("article_tags").insert([
                {
                    "article_id": int(article_id),
                    "tag_id": int(tag_id)
                }
                for tag_id in tag_ids
            ]).execute()

        return redirect(url_for("admin_articles"))

    article_response = (
        supabase
        .table("articles")
        .select("*")
        .eq("id", article_id)
        .single()
        .execute()
    )
    article = article_response.data

    existing_authors_response = (
        supabase
        .table("article_authors")
        .select("person_id")
        .eq("article_id", article_id)
        .order("author_order")
        .execute()
    )

    selected_author_ids = [
        row["person_id"]
        for row in (existing_authors_response.data or [])
    ]

    existing_tags_response = (
        supabase
        .table("article_tags")
        .select("tag_id")
        .eq("article_id", article_id)
        .execute()
    )

    selected_tag_ids = [
        row["tag_id"]
        for row in (existing_tags_response.data or [])
    ]

    return render_template(
        "admin/edit_article.html",
        article=article,
        authors=authors,
        all_tags=all_tags,
        selected_author_ids=selected_author_ids,
        selected_tag_ids=selected_tag_ids
    )

@app.route(
    "/reserved-area/articles/<article_id>/translate-en",
    methods=["POST"]
)
def admin_translate_article_en(article_id):
    if not session.get("reserved_access"):
        return redirect(url_for("reserved_area_login"))

    article_response = (
        supabase
        .table("articles")
        .select("id, source_language")
        .eq("id", article_id)
        .single()
        .execute()
    )

    article = article_response.data

    if not article:
        flash("Article not found.", "error")
        return redirect(url_for("admin_articles"))

    if article.get("source_language") != "it":
        flash(
            "English translation is only generated for Italian articles.",
            "error"
        )
        return redirect(
            url_for(
                "admin_edit_article",
                article_id=article_id
            )
        )

    existing_job_response = (
        supabase
        .table("translation_jobs")
        .select("id,status")
        .eq("article_id", article_id)
        .eq("target_language", "en")
        .in_("status", ["pending", "processing"])
        .limit(1)
        .execute()
    )

    if existing_job_response.data:
        flash(
            "Translation is already queued.",
            "info"
        )
        return redirect(
            url_for(
                "admin_edit_article",
                article_id=article_id
            )
        )

    supabase.table("translation_jobs").insert({
        "article_id": int(article_id),
        "target_language": "en",
        "status": "pending"
    }).execute()

    flash(
        "English translation queued.",
        "success"
    )

    return redirect(
        url_for(
            "admin_edit_article",
            article_id=article_id
        )
    )

@app.route("/reserved-area/events/<event_id>/edit", methods=["GET", "POST"])
def admin_edit_event(event_id):

    if not session.get("reserved_access"):
        return redirect(url_for("reserved_area_login"))

    if request.method == "POST":
        image = request.files.get("flyer_image")
        flyer_image_url = request.form.get("flyer_image_url")
        if image and image.filename:
            flyer_image_url = upload_event_image(image)

        supabase.table("events").update({
            "title": request.form.get("title"),
            "slug": request.form.get("slug"),
            "description": request.form.get("description"),
            "flyer_image_url": flyer_image_url,
            "event_report": request.form.get("event_report"),
            "location": request.form.get("location"),
            "start_datetime": request.form.get("start_datetime"),
            "end_datetime": request.form.get("end_datetime") or None,
            "registration_url": request.form.get("registration_url"),
            "is_featured": request.form.get("is_featured") == "on",
            "status": request.form.get("status")
        }).eq("id", event_id).execute()

        return redirect(url_for("admin_events"))

    response = (
        supabase
        .table("events")
        .select("*")
        .eq("id", event_id)
        .single()
        .execute()
    )

    event = response.data

    return render_template(
        "admin/edit_event.html",
        event=event
    )
@app.route("/reserved-area/events/<event_id>/delete", methods=["POST"])
def admin_delete_event(event_id):

    if not session.get("reserved_access"):
        return redirect(url_for("reserved_area_login"))

    supabase.table("events").delete().eq("id", event_id).execute()

    return redirect(url_for("admin_events"))

@app.route("/reserved-area/journal")
def admin_journal():

    if not session.get("reserved_access"):
        return redirect(url_for("reserved_area_login"))

    response = (
        supabase
        .table("journal_editions")
        .select("*")
        .order("publication_date", desc=True)
        .execute()
    )

    editions = response.data or []

    return render_template(
        "admin/journal.html",
        editions=editions
    )

@app.route("/reserved-area/journal/create", methods=["GET", "POST"])
def admin_create_journal_edition():
    if not session.get("reserved_access"):
        return redirect(url_for("reserved_area_login"))

    articles_response = (
        supabase
        .table("articles")
        .select("id, title, slug, published_at")
        .eq("status", "published")
        .order("published_at", desc=True)
        .execute()
    )

    articles = articles_response.data or []

    if request.method == "POST":
        title = (request.form.get("title") or "").strip()
        slug = (request.form.get("slug") or "").strip()
        status = request.form.get("status", "draft")
        is_current = request.form.get("is_current") == "on"

        selected_article_ids = [
            int(article_id)
            for article_id in request.form.getlist(
                "selected_article_ids"
            )
            if article_id.isdigit()
        ]

        if not title or not slug:
            flash("Title and slug are required.", "error")

            return render_template(
                "admin/create_journal.html",
                articles=articles,
            )

        existing_slug = (
            supabase
            .table("journal_editions")
            .select("id")
            .eq("slug", slug)
            .limit(1)
            .execute()
        )

        if existing_slug.data:
            flash("That Journal edition slug is already in use.", "error")

            return render_template(
                "admin/create_journal.html",
                articles=articles,
            )

        if is_current:
            (
                supabase
                .table("journal_editions")
                .update({"is_current": False})
                .neq(
                    "id",
                    "00000000-0000-0000-0000-000000000000",
                )
                .execute()
            )

        edition_result = (
            supabase
            .table("journal_editions")
            .insert({
                "title": title,
                "slug": slug,
                "description": (
                    request.form.get("description") or ""
                ).strip() or None,
                "pdf_url": (
                    request.form.get("pdf_url") or ""
                ).strip() or None,
                "cover_image_url": (
                    request.form.get("cover_image_url") or ""
                ).strip() or None,
                "volume": (
                    int(request.form["volume"])
                    if request.form.get("volume")
                    else None
                ),
                "issue": (
                    int(request.form["issue"])
                    if request.form.get("issue")
                    else None
                ),
                "publication_date": (
                    request.form.get("publication_date") or None
                ),
                "status": status,
                "is_current": is_current,
            })
            .execute()
        )

        edition = edition_result.data[0]
        edition_id = edition["id"]

        if selected_article_ids:
            valid_articles_response = (
                supabase
                .table("articles")
                .select("id")
                .in_("id", selected_article_ids)
                .eq("status", "published")
                .execute()
            )

            valid_article_ids = {
                article["id"]
                for article in (valid_articles_response.data or [])
            }

            relationships = [
                {
                    "journal_edition_id": edition_id,
                    "article_id": article_id,
                    "display_order": position,
                    "is_featured": True,
                }
                for position, article_id
                in enumerate(selected_article_ids, start=1)
                if article_id in valid_article_ids
            ]

            if relationships:
                (
                    supabase
                    .table("journal_articles")
                    .insert(relationships)
                    .execute()
                )

        flash("Journal edition created successfully.", "success")

        return redirect(url_for("admin_journal"))

    return render_template(
        "admin/create_journal.html",
        articles=articles,
    )

@app.route(
    "/reserved-area/journal/<edition_id>/edit",
    methods=["GET", "POST"]
)
def admin_edit_journal_edition(edition_id):
    if not session.get("reserved_access"):
        return redirect(url_for("reserved_area_login"))

    # ---------------------------------
    # Handle the submitted edit form
    # ---------------------------------
    if request.method == "POST":
        is_current = request.form.get("is_current") == "on"

        # Get every selected article checkbox.
        selected_article_ids = [
            int(article_id)
            for article_id in request.form.getlist(
                "selected_article_ids"
            )
            if article_id.isdigit()
        ]

        # Only one Journal edition can be current.
        if is_current:
            (
                supabase
                .table("journal_editions")
                .update({"is_current": False})
                .neq("id", edition_id)
                .execute()
            )

        # Update the edition itself.
        (
            supabase
            .table("journal_editions")
            .update({
                "title": request.form.get("title"),
                "slug": request.form.get("slug"),
                "description": request.form.get("description"),
                "pdf_url": request.form.get("pdf_url"),
                "cover_image_url": request.form.get(
                    "cover_image_url"
                ),
                "volume": (
                    int(request.form["volume"])
                    if request.form.get("volume")
                    else None
                ),
                "issue": (
                    int(request.form["issue"])
                    if request.form.get("issue")
                    else None
                ),
                "publication_date": (
                    request.form.get("publication_date")
                    or None
                ),
                "status": request.form.get("status"),
                "is_current": is_current,
            })
            .eq("id", edition_id)
            .execute()
        )

        # Remove the edition's old article selections.
        (
            supabase
            .table("journal_articles")
            .delete()
            .eq("journal_edition_id", edition_id)
            .execute()
        )

        # Save the new article selections.
        if selected_article_ids:
            relationships = [
                {
                    "journal_edition_id": edition_id,
                    "article_id": article_id,
                    "display_order": position,
                    "is_featured": True,
                }
                for position, article_id
                in enumerate(selected_article_ids, start=1)
            ]

            (
                supabase
                .table("journal_articles")
                .insert(relationships)
                .execute()
            )

        flash("Journal edition updated.", "success")

        return redirect(url_for("admin_journal"))

    # ---------------------------------
    # Display the edit form
    # ---------------------------------

    edition_response = (
        supabase
        .table("journal_editions")
        .select("*")
        .eq("id", edition_id)
        .limit(1)
        .execute()
    )

    if not edition_response.data:
        abort(404)

    edition = edition_response.data[0]

    # Load all published articles.
    articles_response = (
        supabase
        .table("articles")
        .select("id, title, slug, published_at")
        .eq("status", "published")
        .order("published_at", desc=True)
        .execute()
    )

    articles = articles_response.data or []

    # Find which articles are already selected.
    selected_response = (
        supabase
        .table("journal_articles")
        .select("article_id")
        .eq("journal_edition_id", edition_id)
        .execute()
    )

    selected_article_ids = {
        item["article_id"]
        for item in (selected_response.data or [])
    }

    # Send all three variables to the HTML template.
    return render_template(
        "admin/edit_journal.html",
        edition=edition,
        articles=articles,
        selected_article_ids=selected_article_ids,
    )

@app.route("/reserved-area/moot-court")
def admin_moot_court():
    if not session.get("reserved_access"):
        return redirect(url_for("reserved_area_login"))

    response = supabase.table("moot_court_competitions").select("*").order("date", desc=True).execute()
    competitions = response.data or []

    return render_template("admin/moot_court.html", competitions=competitions)

@app.route("/reserved-area/moot-court/create", methods=["GET", "POST"])
def admin_create_competition():
    if not session.get("reserved_access"):
        return redirect(url_for("reserved_area_login"))

    if request.method == "POST":
        title = (request.form.get("title") or "").strip()
        slug = slugify(title)

        supabase.table("moot_court_competitions").insert({
            "title": title,
            "slug": slug,
            "description": request.form.get("description"),
            "date": request.form.get("date") or None,
            "cover_image_url": request.form.get("cover_image_url"),
            "status": request.form.get("status")
        }).execute()

        return redirect(url_for("admin_moot_court"))

    return render_template("admin/create_competition.html")

@app.route("/reserved-area/moot-court/<competition_id>/edit", methods=["GET", "POST"])
def admin_edit_competition(competition_id):
    if not session.get("reserved_access"):
        return redirect(url_for("reserved_area_login"))

    if request.method == "POST":
        supabase.table("moot_court_competitions").update({
            "title": request.form.get("title"),
            "description": request.form.get("description"),
            "date": request.form.get("date") or None,
            "cover_image_url": request.form.get("cover_image_url"),
            "status": request.form.get("status")
        }).eq("id", competition_id).execute()

        return redirect(url_for("admin_moot_court"))

    response = supabase.table("moot_court_competitions").select("*").eq("id", competition_id).single().execute()
    competition = response.data

    return render_template("admin/edit_competition.html", competition=competition)

@app.route("/reserved-area/moot-court/<competition_id>/delete", methods=["POST"])
def admin_delete_competition(competition_id):
    if not session.get("reserved_access"):
        return redirect(url_for("reserved_area_login"))

    supabase.table("moot_court_competitions").delete().eq("id", competition_id).execute()
    return redirect(url_for("admin_moot_court"))

@app.route("/reserved-area/podcast")
def admin_podcast():
    if not session.get("reserved_access"):
        return redirect(url_for("reserved_area_login"))

    response = supabase.table("podcast_episodes").select("*").order("date", desc=True).execute()
    episodes = response.data or []

    return render_template("admin/podcast.html", episodes=episodes)

@app.route("/reserved-area/podcast/create", methods=["GET", "POST"])
def admin_create_episode():
    if not session.get("reserved_access"):
        return redirect(url_for("reserved_area_login"))

    if request.method == "POST":
        title = (request.form.get("title") or "").strip()
        slug = slugify(title)

        supabase.table("podcast_episodes").insert({
            "title": title,
            "slug": slug,
            "description": request.form.get("description"),
            "date": request.form.get("date") or None,
            "spotify_url": request.form.get("spotify_url"),
            "cover_image_url": request.form.get("cover_image_url"),
            "status": request.form.get("status")
        }).execute()

        return redirect(url_for("admin_podcast"))

    return render_template("admin/create_episode.html")

@app.route("/reserved-area/podcast/<episode_id>/edit", methods=["GET", "POST"])
def admin_edit_episode(episode_id):
    if not session.get("reserved_access"):
        return redirect(url_for("reserved_area_login"))

    if request.method == "POST":
        supabase.table("podcast_episodes").update({
            "title": request.form.get("title"),
            "description": request.form.get("description"),
            "date": request.form.get("date") or None,
            "spotify_url": request.form.get("spotify_url"),
            "cover_image_url": request.form.get("cover_image_url"),
            "status": request.form.get("status")
        }).eq("id", episode_id).execute()

        return redirect(url_for("admin_podcast"))

    response = supabase.table("podcast_episodes").select("*").eq("id", episode_id).single().execute()
    episode = response.data

    return render_template("admin/edit_episode.html", episode=episode)

@app.route("/reserved-area/podcast/<episode_id>/delete", methods=["POST"])
def admin_delete_episode(episode_id):
    if not session.get("reserved_access"):
        return redirect(url_for("reserved_area_login"))

    supabase.table("podcast_episodes").delete().eq("id", episode_id).execute()
    return redirect(url_for("admin_podcast"))

@app.route("/search")
def search():

    query = request.args.get("q", "").strip()

    articles = []
    people = []
    journal_editions = []
    events = []

    if query:

        articles_response = (
            supabase
            .table("articles")
            .select("*")
            .or_(
                f"title.ilike.%{query}%,"
                f"excerpt.ilike.%{query}%,"
                f"content.ilike.%{query}%"
            )
            .eq("status", "published")
            .execute()
        )

        people_response = (
            supabase
            .table("people")
            .select("*")
            .or_(
                f"name.ilike.%{query}%,"
                f"role.ilike.%{query}%,"
                f"bio.ilike.%{query}%"
            )
            .execute()
        )

        journal_response = (
            supabase
            .table("journal_editions")
            .select("*")
            .or_(
                f"title.ilike.%{query}%,"
                f"description.ilike.%{query}%"
            )
            .eq("status", "published")
            .execute()
        )

        event_response = (
            supabase
            .table("events")
            .select("*")
            .or_(
                f"title.ilike.%{query}%,"
                f"description.ilike.%{query}%,"
                f"event_report.ilike.%{query}%"
            )
            .eq("status", "published")
            .execute()
        )

        articles = articles_response.data or []
        people = people_response.data or []
        journal_editions = journal_response.data or []
        events = event_response.data or []

    return render_template(
        "search.html",
        query=query,
        articles=articles,
        people=people,
        journal_editions=journal_editions,
        events=events
    )

@app.route("/our-work")
def our_work():
    return render_template("our_work/index.html")

@app.route("/our-work/articles")
def articles():
    selected_tag = request.args.get("tag")
    
    search_query = request.args.get("q", "").strip()
    
    page = request.args.get("page", 1, type=int)
    per_page = 12

    if page < 1:
        page = 1

    tags_response = (
        supabase
        .table("tags")
        .select("*")
        .order("name")
        .execute()
    )
    all_tags = tags_response.data or []

    articles_response = (
        supabase
        .table("articles")
        .select(
            "*, "
            "author_links:article_authors("
            "author_order, "
            "person:people(*)"
            "), "
            "tags:article_tags("
            "tag:tags(*)"
            ")"
        )
        .eq("status", "published")
        .order("published_at", desc=True)
        .execute()
    )

    articles = articles_response.data or []

    # Convert the junction-table response into a simple article["authors"] list.
    for article in articles:
        author_links = article.pop("author_links", []) or []

        author_links.sort(
            key=lambda link: link.get("author_order") or 0
        )

        article["authors"] = [
            link["person"]
            for link in author_links
            if link.get("person")
        ]
        # Search articles by title, excerpt, content, author or tag.
        if search_query:
            query_lower = search_query.lower()

            articles = [
                article
                for article in articles
                if (
                    query_lower in (article.get("title") or "").lower()
                    or query_lower in (article.get("excerpt") or "").lower()
                    or query_lower in (article.get("content") or "").lower()

                    or any(
                        query_lower in (author.get("name") or "").lower()
                        for author in (article.get("authors") or [])
                    )

                    or any(
                        item.get("tag")
                        and query_lower in (item["tag"].get("name") or "").lower()
                        for item in (article.get("tags") or [])
                    )
                )
            ]

    # Filter articles by their selected tag.
    if selected_tag and selected_tag != "all":
        articles = [
            article
            for article in articles
            if any(
                item.get("tag")
                and item["tag"].get("slug") == selected_tag
                for item in (article.get("tags") or [])
            )
        ]

    featured_article = next(
        (
            article
            for article in articles
            if article.get("is_featured")
        ),
        None
    )

    latest_articles_all = [
    article
    for article in articles
    if not article.get("is_featured")
    ]

    total_latest_articles = len(latest_articles_all)

    total_pages = max(
        1,
        (total_latest_articles + per_page - 1) // per_page
    )

    if page > total_pages:
        page = total_pages

    start = (page - 1) * per_page
    end = start + per_page

    latest_articles = latest_articles_all[start:end]

    most_read = sorted(
        articles,
        key=lambda article: article.get("views") or 0,
        reverse=True
    )[:3]

    return render_template(
        "our_work/articles.html",
        articles=articles,
        featured_article=featured_article,
        latest_articles=latest_articles,
        all_tags=all_tags,
        selected_tag=selected_tag,
        most_read=most_read,
        page=page,
        total_pages=total_pages,
        total_latest_articles=total_latest_articles,
        search_query=search_query,
    )

def get_article_translation(article_id, language):
    response = (
        supabase
        .table("article_translations")
        .select("*")
        .eq("article_id", article_id)
        .eq("language", language)
        .limit(1)
        .execute()
    )

    rows = response.data or []

    if not rows:
        return None

    return rows[0]

@app.route("/our-work/articles/<slug>")
def article_detail(slug):
    requested_language = request.args.get("lang")
    response = (
        supabase
        .table("articles")
        .select("*, author:people!articles_author_id_fkey(*), tags:article_tags(tag:tags(*))")
        .eq("slug", slug)
        .eq("status", "published")
        .limit(1)
        .execute()
    )

    rows = response.data or []
    if not rows:
        abort(404)

    article = rows[0]

    source_language = article.get("source_language") or "en"

    if requested_language not in ("it", "en"):
        requested_language = source_language

    displayed_article = article.copy()
    is_translation = False

    if requested_language != source_language:
        translation = get_article_translation(
            article["id"],
            requested_language
        )

        if translation:
            displayed_article["title"] = translation.get("title")
            displayed_article["excerpt"] = translation.get("excerpt")
            displayed_article["content"] = translation.get("content")
            is_translation = True
        else:
            requested_language = source_language

    # View counting should never make the article itself unavailable.
    try:
        supabase.table("articles").update({
            "views": (article.get("views") or 0) + 1
        }).eq("id", article["id"]).execute()
    except Exception:
        app.logger.exception("Failed to increment article view count for %s", article.get("id"))

    return render_template(
        "our_work/article_detail.html",
        article=displayed_article,
        source_language=source_language,
        current_language=requested_language,
        is_translation=is_translation
    )

@app.route("/our-work/events")
def events():
    now = datetime.now(timezone.utc).isoformat()

    # ---------------------------------------------------------
    # PAGINATION
    # ---------------------------------------------------------

    page = request.args.get("page", 1, type=int)
    per_page = 9

    if page < 1:
        page = 1

    start = (page - 1) * per_page
    end = start + per_page - 1


    # ---------------------------------------------------------
    # FEATURED EVENT
    # ---------------------------------------------------------

    featured_response = (
        supabase
        .table("events")
        .select(
            "title,slug,description,flyer_image_url,"
            "location,start_datetime,registration_url"
        )
        .eq("is_featured", True)
        .eq("status", "published")
        .gte("start_datetime", now)
        .order("start_datetime")
        .limit(1)
        .execute()
    )

    featured_event = (
        featured_response.data[0]
        if featured_response.data
        else None
    )


    # ---------------------------------------------------------
    # PAST EVENTS
    # ---------------------------------------------------------

    past_response = (
        supabase
        .table("events")
        .select(
            "title,slug,description,flyer_image_url,start_datetime",
            count="exact"
        )
        .eq("status", "published")
        .lt("start_datetime", now)
        .order("start_datetime", desc=True)
        .range(start, end)
        .execute()
    )

    past_events = past_response.data or []
    total_past_events = past_response.count or 0

    total_pages = max(
        1,
        (total_past_events + per_page - 1) // per_page
    )


    # ---------------------------------------------------------
    # TEMPLATE
    # ---------------------------------------------------------

    return render_template(
        "our_work/events.html",
        featured_event=featured_event,
        past_events=past_events,
        page=page,
        total_pages=total_pages,
        total_past_events=total_past_events
    )
@app.route("/events/<slug>")
def event_detail(slug):
    response = (
        supabase
        .table("events")
        .select(
            "title,slug,description,flyer_image_url,"
            "start_datetime,location,registration_url,event_report"
        )
        .eq("slug", slug)
        .eq("status", "published")
        .single()
        .execute()
    )

    event = response.data

    return render_template(
        "our_work/event_detail.html",
        event=event
    )


@app.route("/our-work/team-building")
def team_building():
    return render_template("our_work/team_building.html")


@app.route("/our-work/moot-court")
def moot_court():
    response = supabase.table("moot_court_competitions").select("*").eq("status", "published").order("date", desc=True).execute()
    competitions = response.data or []
    return render_template("our_work/moot_court.html", competitions=competitions)

@app.route("/our-work/podcast")
def podcast():
    per_page = 6
    page = max(1, request.args.get("page", default=1, type=int))

    latest_response = (
        supabase
        .table("podcast_episodes")
        .select("*", count="exact")
        .eq("status", "published")
        .order("date", desc=True)
        .order("slug")
        .limit(1)
        .execute()
    )

    latest = latest_response.data[0] if latest_response.data else None

    # The featured episode is excluded from the paginated archive.
    total = max(0, (latest_response.count or 0) - 1)
    total_pages = max(1, (total + per_page - 1) // per_page)
    page = min(page, total_pages)
    start = (page - 1) * per_page

    episodes = []

    if latest and total:
        response = (
            supabase
            .table("podcast_episodes")
            .select("*")
            .eq("status", "published")
            .neq("id", latest["id"])
            .order("date", desc=True)
            .order("slug")
            .range(start, start + per_page - 1)
            .execute()
        )

        episodes = response.data or []

    return render_template(
        "our_work/podcast.html",
        latest=latest,
        episodes=episodes,
        page=page,
        total_pages=total_pages,
        total=total,
        first_item=start + 1 if total else 0,
        last_item=min(start + per_page, total),
    )

@app.route("/our-work/moot-court/<slug>")
def competition_detail(slug):
    response = supabase.table("moot_court_competitions").select("*").eq("slug", slug).eq("status", "published").single().execute()
    competition = response.data
    return render_template("our_work/competition_detail.html", competition=competition)

@app.route("/our-work/podcast/<slug>")
def episode_detail(slug):
    response = supabase.table("podcast_episodes").select("*").eq("slug", slug).eq("status", "published").single().execute()
    episode = response.data
    return render_template("our_work/episode_detail.html", episode=episode)

@app.route("/our-work/journal")
def journal():
    response = (
        supabase
        .table("journal_editions")
        .select("*")
        .eq("status", "published")
        .order("publication_date", desc=True)
        .order("slug")
        .execute()
    )

    published_editions = response.data or []

    # Use the designated current edition, otherwise the latest published one.
    current_edition = next(
        (
            edition
            for edition in published_editions
            if edition.get("is_current")
        ),
        published_editions[0] if published_editions else None,
    )

    selected_pieces = []

    if current_edition:
        pieces_response = (
            supabase
            .table("journal_articles")
            .select("display_order, is_featured, article:articles(*)")
            .eq("journal_edition_id", current_edition["id"])
            .eq("is_featured", True)
            .order("display_order")
            .execute()
        )

        selected_pieces = [
            item
            for item in pieces_response.data or []
            if item.get("article")
            and item["article"].get("status") == "published"
            and item["article"].get("slug")
        ]

    editions = [
        edition
        for edition in published_editions
        if current_edition
        and edition["id"] != current_edition["id"]
    ]

    return render_template(
        "our_work/journal.html",
        current_edition=current_edition,
        selected_pieces=selected_pieces,
        editions=editions,
    )

@app.route("/journal/<slug>")
def journal_detail(slug):
    # Load the requested published journal edition.
    edition_response = (
        supabase
        .table("journal_editions")
        .select("*")
        .eq("slug", slug)
        .eq("status", "published")
        .limit(1)
        .execute()
    )

    if not edition_response.data:
        abort(404)

    edition = edition_response.data[0]

    # Load the articles linked to this edition.
    articles_response = (
        supabase
        .table("journal_articles")
        .select(
            "display_order, "
            "is_featured, "
            "article:articles("
            "id, "
            "title, "
            "slug, "
            "excerpt, "
            "published_at, "
            "author_links:article_authors("
            "author_order, "
            "person:people("
            "id, "
            "name, "
            "slug"
            ")"
            ")"
            ")"
        )
        .eq("journal_edition_id", edition["id"])
        .order("display_order")
        .execute()
    )

    journal_articles = []

    for relationship in articles_response.data or []:
        article = relationship.get("article")

        if not article:
            continue

        # Convert the article-author relationships into a simple authors list.
        author_links = article.pop("author_links", []) or []

        author_links.sort(
            key=lambda link: link.get("author_order") or 0
        )

        article["authors"] = [
            link["person"]
            for link in author_links
            if link.get("person")
        ]

        article["display_order"] = relationship.get("display_order")
        article["is_featured"] = relationship.get("is_featured", False)

        journal_articles.append(article)

    # Make the articles available as edition.articles in Jinja.
    edition["articles"] = journal_articles

    return render_template(
        "our_work/journal_detail.html",
        edition=edition,
    )

@app.route("/networking")
def networking():
    return render_template("networking.html")

@app.route("/privacy")
def privacy():
    return render_template("privacy.html")

@app.route("/contact")
def contact():
    return render_template("contact.html")

@app.route("/test-db")
def test_db():
    if not session.get("reserved_access"):
        abort(404)

    response = (
        supabase
        .table("articles")
        .select("*")
        .execute()
    )

    return str(response.data)

@app.route("/people")
def people():
    per_page = 20
    page = max(1, request.args.get("page", default=1, type=int))

    # Preserve people without a division while excluding these groups.
    division_filter = (
        "division.is.null,"
        "division.not.in.(leadership,heads,past_president,alumni)"
    )

    count_response = (
        supabase
        .table("people")
        .select("slug", count="exact")
        .or_(division_filter)
        .range(0, 0)
        .execute()
    )

    total = count_response.count or 0
    total_pages = max(1, (total + per_page - 1) // per_page)
    page = min(page, total_pages)
    start = (page - 1) * per_page

    response = (
        supabase
        .table("people")
        .select("name,role,bio,slug")
        .or_(division_filter)
        .order("name")
        .order("slug")
        .range(start, start + per_page - 1)
        .execute()
    )

    return render_template(
        "people/index.html",
        people=response.data or [],
        page=page,
        total_pages=total_pages,
        total=total,
        first_item=start + 1 if total else 0,
        last_item=min(start + per_page, total),
    )

@app.route("/alumni")
def alumni():
    per_page = 18
    page = max(1, request.args.get("page", default=1, type=int))

    count_response = (
        supabase
        .table("people")
        .select("slug", count="exact")
        .eq("division", "alumni")
        .range(0, 0)
        .execute()
    )

    total = count_response.count or 0
    total_pages = max(1, (total + per_page - 1) // per_page)
    page = min(page, total_pages)
    start = (page - 1) * per_page

    response = (
        supabase
        .table("people")
        .select("*")
        .eq("division", "alumni")
        .order("name")
        .order("slug")
        .range(start, start + per_page - 1)
        .execute()
    )

    return render_template(
        "people/alumni.html",
        alumni=response.data or [],
        page=page,
        total_pages=total_pages,
        total=total,
        first_item=start + 1 if total else 0,
        last_item=min(start + per_page, total),
        page_numbers=range(
            max(1, page - 2),
            min(total_pages, page + 2) + 1,
        ),
    )

@app.route("/people/<slug>")
def person_detail(slug):
    person_response = (
        supabase
        .table("people")
        .select("*")
        .eq("slug", slug)
        .limit(1)
        .execute()
    )

    people_rows = person_response.data or []
    if not people_rows:
        abort(404)

    person = people_rows[0]

    links_response = (
        supabase
        .table("article_authors")
        .select("article_id")
        .eq("person_id", person["id"])
        .execute()
    )
    article_ids = [row["article_id"] for row in (links_response.data or [])]

    articles = []
    if article_ids:
        articles_response = (
            supabase
            .table("articles")
            .select("*, tags:article_tags(tag:tags(*))")
            .in_("id", article_ids)
            .eq("status", "published")
            .order("published_at", desc=True)
            .execute()
        )
        articles = articles_response.data or []

    return render_template(
        "people/detail.html",
        person=person,
        articles=articles
    )

if __name__ == "__main__":
    app.run(debug=True)