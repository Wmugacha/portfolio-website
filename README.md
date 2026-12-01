# Portfolio site

A static portfolio for a backend engineer. All content lives in one file,
`content/site.json`. A small Python script turns it into plain HTML, and a
single Nginx container serves the result.

- No JavaScript framework and no database. The only script is a 1 KB theme toggle.
- Architecture diagrams are described in the JSON file and drawn as inline SVG at build time.
- Link-preview images for LinkedIn and X are generated at build time from the same content.
- Light and dark themes, self-hosted fonts, strict security headers.

```
content/site.json        everything you edit: profile, projects, skills, about
public/                  files copied to the site root as they are (resume.pdf goes here)
build.py                 the build script (python build.py)
generator/diagram.py     draws the architecture diagrams as SVG
generator/og.py          draws the link-preview images and icons
templates/               page layouts (Jinja2)
assets/                  stylesheet, theme script, fonts, favicon
deploy/                  Nginx config for the container, Caddy site block for the server
Dockerfile               builds the site, then copies it into an Nginx image
docker-compose.yml       runs the container next to your other projects
```

## Run it locally

You need Python 3.10 or newer.

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python build.py --serve
```

Open http://localhost:8000. The site rebuilds whenever you save a file in
`content/`, `templates/`, `assets/` or `public/`; refresh the browser to see it.
`python build.py` on its own writes the site to `dist/` and exits.

To try the real container locally instead:

```bash
docker build -t portfolio-site .
docker run --rm -p 8003:80 portfolio-site      # http://localhost:8003
```

## Before you deploy: three things to set

1. **Your domain.** `site.url` in `content/site.json` is set to
   `https://wilfredmugacha.com`. The canonical links, the sitemap and the
   LinkedIn preview image all depend on it, so change it if the site will live
   somewhere else.
2. **Your résumé.** Save the PDF as `public/resume.pdf`. The "Résumé (PDF)"
   links appear on the next build. Until the file exists the links are left
   out, so the site never ships a dead link. To link to a file hosted
   elsewhere, set `profile.resume` to its full `https://` address.
3. **The copy.** Read the two project pages once. The "Decisions and
   trade-offs" sections were written from the code in your repositories;
   make sure each one says what you would say in an interview.

## Edit the content

Everything is in `content/site.json`.

| Key | What it controls |
| --- | --- |
| `site` | Domain, meta description, X handle for link previews |
| `profile` | Name, positioning statement, intro, email, résumé, profile links |
| `projects` | Project cards on the home page and one detail page each |
| `skills` | Skill groups, shown as plain lists |
| `about` | Paragraphs of the About section |
| `contact` | The sentence above your email address |

Inside any text you can use three marks:

- `` `code` `` for identifiers, endpoints and commands
- `**bold**`
- `[link text](https://example.com)`

Straight quotes are turned into typographic ones for you.

## Add a new project

Add one object to the `projects` list. Only `slug`, `title` and `summary` are
required; every other section appears on the page only if you fill it in.

```json
{
  "slug": "inventory-api",
  "title": "Inventory API",
  "featured": false,
  "tagline": "One sentence shown under the title and in link previews.",
  "summary": "Two sentences for the card on the home page.",
  "highlights": ["Three short points for the card", "…", "…"],
  "stack_summary": ["FastAPI", "PostgreSQL", "Redis"],
  "links": [
    { "label": "Repository", "url": "https://github.com/you/inventory-api" },
    { "label": "Live API docs", "url": "https://inventory.example.com/docs" }
  ],
  "problem": ["First paragraph.", "Second paragraph."],
  "capabilities": ["What it does, one item per line."],
  "diagram": { "caption": "…", "nodes": [], "groups": [], "edges": [] },
  "flow": { "title": "Path of a request", "steps": ["Step one.", "Step two."] },
  "decisions": [
    { "title": "What you chose", "decision": "Why.", "tradeoff": "What it cost." }
  ],
  "limitations": ["What is not done yet, one item per line."],
  "stack": [
    { "group": "API", "items": ["Python", "FastAPI"] }
  ]
}
```

- `slug` becomes the address: `/projects/inventory-api/`. Lowercase letters, digits and hyphens.
- `featured: true` puts the project first, gives it the large card and shows its diagram on the home page.
- Projects appear in the order they have in the file, featured ones first.
- The sitemap, link-preview image and "Next project" link are created for you.

Then rebuild: `python build.py` locally, or `docker compose up -d --build` on the server.

### Draw the architecture diagram

You place boxes on a grid and say which ones are connected. The build works
out the coordinates and the arrow routes.

```
        col 0        col 1        col 2
row 0                [client]
row 1   [stripe]     [web]        [worker]
row 2                [db]
```

```json
"diagram": {
  "caption": "One or two sentences shown under the figure.",
  "nodes": [
    { "id": "client", "label": "Client", "sub": "API consumer", "col": 1, "row": 0, "kind": "actor" },
    { "id": "stripe", "label": "Stripe", "sub": "Billing", "col": 0, "row": 1, "kind": "external" },
    { "id": "web", "label": "Web", "sub": "FastAPI", "col": 1, "row": 1 },
    { "id": "worker", "label": "Worker", "sub": "Celery", "col": 2, "row": 1 },
    { "id": "db", "label": "PostgreSQL", "sub": "Managed", "col": 1, "row": 2, "kind": "external" }
  ],
  "groups": [
    { "label": "Docker Compose on a GCP VPS", "nodes": ["web", "worker"], "label_at": "top-right" }
  ],
  "edges": [
    { "from": "client", "to": "web", "label": "HTTPS + JWT", "accent": true },
    { "from": "web", "to": "stripe", "label": ["Checkout", "webhooks"], "both": true },
    { "from": "web", "to": "worker", "label": "task" },
    { "from": "web", "to": "db" },
    { "from": "worker", "to": "db", "label": "results" }
  ]
}
```

**Nodes**

- `col` and `row` start at 0. Two nodes cannot share a cell.
- `kind`: leave it out for your own services, `"external"` for managed or third-party services (dashed box), `"actor"` for clients (rounded box).
- `label` fits about 17 characters and `sub` about 23.

**Groups** draw a panel around the nodes they list, for example everything that runs on one server. `label_at` is `top-left`, `top-right`, `bottom-left` or `bottom-right`; pick a corner no arrow passes through.

**Edges**

- Nodes in the same row or column are joined by a straight arrow. Otherwise the arrow turns one corner.
- `label`: a string, or two strings for a line above and a line below the arrow. Between neighbouring boxes there is room for about 10 characters.
- `both: true` puts an arrowhead at each end.
- `accent: true` draws the arrow in green. Use it for the one path your walkthrough describes.
- `route: "hv"` makes a cornered arrow leave sideways and arrive from above or below. The default, `"vh"`, leaves from the top or bottom and arrives from the side.
- `label_side`: `"below"` for horizontal arrows, `"left"` for vertical ones, when the default position collides with something.

If a diagram needs more than the grid can do, draw it elsewhere, save it as
SVG and point to it instead: `"diagram": { "svg_file": "content/my-diagram.svg", "caption": "…" }`.
The file is inlined as it is.

### What the build checks

The build stops with a plain message when the JSON is invalid (with line and
column), a required field is missing, two projects share a slug, a link has no
scheme, or a diagram edge or group names a node that does not exist. It prints
a note, without stopping, when a diagram label is probably too long for its
box or arrow.

## Deploy

The site runs next to the two APIs on the same server, behind the Caddy
container that already handles their HTTPS.

```
visitor --HTTPS--> Caddy container (ports 80 and 443, Let's Encrypt)
                     |-- agritech.wilfredmugacha.com --> agritech_web
                     |-- shop.wilfredmugacha.com     --> django_app2
                     +-- wilfredmugacha.com          --> portfolio-site (Nginx, static files)
```

Caddy and all three apps share the external Docker network `portfolio-network`,
so Caddy reaches this container by name. The container also publishes port
8003 on `127.0.0.1`, only so you can test it from the server itself. Nginx
serving static files uses a few MB of memory, which matters on a 1 GB instance.

### 1. Start the container

Put the project on the server (push it to a GitHub repository and clone it, or
copy the folder with `scp`), then:

```bash
cd portfolio
docker compose up -d --build
curl -I http://127.0.0.1:8003/        # expect: HTTP/1.1 200 OK
```

### 2. Point the domain at the server

In Cloudflare, add `A` records for `wilfredmugacha.com` and `www`, pointing at
the server's external IP, with the same proxy setting as the existing `agritech`
and `shop` records. If those records are proxied (orange cloud), keep the SSL/TLS
mode at **Full (strict)**.

### 3. Add the site to Caddy

On the server, in the folder with the Caddy compose file
(`backend/infra/caddy/` in the Agritech-SAAS-Backend clone):

1. Copy the two blocks from `deploy/Caddyfile.portfolio` into `Caddyfile`.
2. Add `PORTFOLIO_DOMAIN=wilfredmugacha.com` to the `.env` file next to it.
3. Recreate Caddy so it reads the new variable:

   ```bash
   docker compose up -d --force-recreate
   docker compose logs -f caddy      # watch for "certificate obtained successfully"
   ```

The certificates for the API domains are kept in the `caddy_data` volume, so
recreating the container does not re-issue them.

Check it:

```bash
curl -I https://wilfredmugacha.com/          # 200, with a strict-transport-security header
curl -I http://wilfredmugacha.com/           # redirect to https
curl -I https://www.wilfredmugacha.com/      # 301 to https://wilfredmugacha.com/
```

If the certificate request fails, the usual causes are a DNS record that has
not propagated yet, or Cloudflare's SSL/TLS mode set to Flexible.

### 4. Check the link preview

Paste your address into LinkedIn's Post Inspector
(https://www.linkedin.com/post-inspector/). It shows the preview and refreshes
LinkedIn's cached copy, which you will need after changing your name, tagline
or a project title.

### Update the site later

Edit `content/site.json`, then on the server:

```bash
git pull
docker compose up -d --build
```

The new container replaces the old one in a couple of seconds. Pages are
served with `Cache-Control: no-cache`, so visitors see the update immediately;
CSS and JavaScript file names contain a hash of their content, so they are
cached for a year and still change when you edit them.

### On a server without Caddy

`deploy/without-caddy/nginx-host.conf` is a host Nginx config for the same
container, with TLS from Certbot. Use it only where nothing else owns ports 80
and 443:

```bash
sudo apt install -y nginx certbot python3-certbot-nginx
sudo certbot certonly --nginx -d yourdomain.com -d www.yourdomain.com \
  --deploy-hook "systemctl reload nginx"
sudo cp deploy/without-caddy/nginx-host.conf /etc/nginx/sites-available/portfolio
sudo sed -i 's/example\.com/yourdomain.com/g' /etc/nginx/sites-available/portfolio
sudo ln -s /etc/nginx/sites-available/portfolio /etc/nginx/sites-enabled/portfolio
sudo nginx -t && sudo systemctl reload nginx
```

## Change the look

- **Colours.** The variables at the top of `assets/css/site.css`. Light and dark values are listed separately; the dark set appears twice (system setting and manual toggle), so change both.
- **Fonts.** Besley for headings, Libre Franklin for text, IBM Plex Mono for code. All three are self-hosted under the SIL Open Font License; the licence files are in `assets/fonts/`. To swap one, replace the `.woff2` file and the matching `@font-face` rule.
- **Link-preview images.** `generator/og.py`. It uses its own copies of the fonts in `generator/fonts/`.
- **Diagram sizes.** The constants at the top of `generator/diagram.py`; colours and type sizes are in the "Diagrams" section of the stylesheet.

## How the pieces fit

- `build.py` reads the JSON, checks it, renders the templates and writes `dist/`. Nothing in `dist/` is edited by hand; it is rebuilt from scratch every time.
- `Dockerfile` has two stages. The first installs Python, Jinja2 and Pillow and runs the build. The second is `nginx:stable-alpine` with the built files copied in. Python is not in the final image.
- `deploy/nginx-container.conf` runs inside the container: compression, cache lifetimes, the 404 page, and security headers including a Content-Security-Policy that allows only the site's own files.
- `deploy/Caddyfile.portfolio` is the site block for the Caddy that fronts all three apps: TLS, the redirects, and the proxy to the container.
