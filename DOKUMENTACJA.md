# Dokumentacja projektu — Rozproszony Web Scraper

**Przedmiot:** Przetwarzanie równoległe i rozproszone  
**Technologia:** Python, Flask, Docker, MongoDB  
**Repozytorium:** https://github.com/Sakor0/projekt_przetwarzanie_rownolegle

---

## Spis treści

1. [Cel i zakres projektu](#1-cel-i-zakres-projektu)
2. [Architektura systemu](#2-architektura-systemu)
3. [Struktura plików projektu](#3-struktura-plików-projektu)
4. [Profil danych — co jest scrapowane](#4-profil-danych--co-jest-scrapowane)
5. [Moduł 1 — Interfejs webowy](#5-moduł-1--interfejs-webowy)
6. [Moduł 2 — Silnik scrapowania](#6-moduł-2--silnik-scrapowania)
7. [Moduł 3 — Baza danych MongoDB](#7-moduł-3--baza-danych-mongodb)
8. [Przetwarzanie równoległe — multiprocessing i asyncio](#8-przetwarzanie-równoległe--multiprocessing-i-asyncio)
9. [Parsowanie danych — BeautifulSoup](#9-parsowanie-danych--beautifulsoup)
10. [Konteneryzacja Docker](#10-konteneryzacja-docker)
11. [Uruchomienie projektu](#11-uruchomienie-projektu)
12. [Demonstracja działania](#12-demonstracja-działania)
13. [Wyniki scrapowania](#13-wyniki-scrapowania)
14. [Skalowanie systemu](#14-skalowanie-systemu)
15. [Podsumowanie](#15-podsumowanie)

---

## 1. Cel i zakres projektu

Celem projektu jest zbudowanie **rozproszonej aplikacji do scrapowania stron internetowych**, która:

- pobiera treść wskazanych witryn internetowych,
- parsuje HTML przy użyciu biblioteki **BeautifulSoup**,
- wydobywa dane według zdefiniowanego profilu (5 grup danych),
- zapisuje wyniki w bazie danych **MongoDB**,
- przetwarza zadania **równolegle** z użyciem `multiprocessing` i `asyncio`,
- jest podzielona na **3 niezależne moduły** uruchamiane w kontenerach Docker,
- udostępnia **interfejs graficzny** w przeglądarce (Flask).

---

## 2. Architektura systemu

System składa się z trzech kontenerów Docker komunikujących się przez wewnętrzną sieć:

```
┌─────────────────────────────────────────────────────────────────────┐
│                          Docker network                             │
│                                                                     │
│   ┌────────────────┐    HTTP REST     ┌────────────────┐            │
│   │                │  ─────────────►  │                │            │
│   │  INTERFEJS     │                  │    SILNIK      │            │
│   │  Flask Web UI  │                  │  Scraper API   │            │
│   │  port 5000     │                  │  port 5001     │            │
│   │                │                  │                │            │
│   └────────────────┘                  └───────┬────────┘            │
│           ▲                                   │ pymongo             │
│           │                                   ▼                     │
│    Przeglądarka                       ┌────────────────┐            │
│    użytkownika                        │   BAZA DANYCH  │            │
│                                       │   MongoDB 7    │            │
│                                       │   port 27017   │            │
│                                       └────────────────┘            │
└─────────────────────────────────────────────────────────────────────┘
```

### Uzasadnienie podziału na moduły

| Moduł | Kontener | Uzasadnienie |
|---|---|---|
| Interfejs | `scraper_interface` | Oddzielenie warstwy prezentacji od logiki biznesowej. Można uruchomić wiele instancji UI bez wpływu na silnik. |
| Silnik | `scraper_engine` | Izolacja zasobochłonnego przetwarzania (multiprocessing). Można skalować niezależnie od UI. |
| Baza danych | `scraper_mongo` | Standardowa praktyka — BD jako osobny serwis. Dane przeżywają restart silnika i interfejsu. |

---

> **📸 SCREEN 1** — Zrzut ekranu z Docker Desktop lub terminala pokazujący 3 działające kontenery (`docker ps`)
>
> *Wstaw screenshot tutaj*

---

## 3. Struktura plików projektu

```
projekt-rozproszone/
│
├── docker-compose.yml          ← orchestracja 3 kontenerów
├── .env                        ← zmienne środowiskowe
├── .gitignore
│
├── engine/                     ═══ KONTENER: silnik scrapowania ═══
│   ├── Dockerfile
│   ├── requirements.txt
│   ├── main.py                 ← Flask REST API (punkt wejścia)
│   ├── scraper_engine.py       ← multiprocessing + asyncio (rdzeń)
│   ├── parser.py               ← BeautifulSoup — ekstrakcja danych
│   └── db.py                   ← operacje MongoDB
│
├── interface/                  ═══ KONTENER: interfejs webowy ═══
│   ├── Dockerfile
│   ├── requirements.txt
│   ├── app.py                  ← Flask web app (punkt wejścia)
│   └── templates/
│       ├── base.html           ← szablon bazowy (Bootstrap 5)
│       ├── index.html          ← lista zadań
│       ├── new_job.html        ← formularz nowego zadania
│       ├── job_detail.html     ← status i postęp zadania
│       └── results.html        ← wyniki scrapowania
│
└── mongo/                      ═══ KONTENER: baza danych ═══
    └── init.js                 ← skrypt inicjalizujący kolekcje i indeksy
```

---

## 4. Profil danych — co jest scrapowane

Z każdej scrapowanej strony internetowej silnik automatycznie wydobywa **5 grup danych**:

### Grupa 1 — Adresy e-mail

Wyszukiwanie dwutorowe:
- linki `<a href="mailto:kontakt@firma.pl">` — bezpośrednie adresy w HTML,
- wyrażenie regularne `\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b` przeszukujące cały tekst strony.

### Grupa 2 — Numery telefonów

Trzy wzorce regex obejmujące formaty:
- polski: `+48 123 456 789`, `123-456-789`,
- europejski: `+49 30 12345678`,
- z nawiasami: `(22) 123-45-67`.

Dodatkowo linki `<a href="tel:+48123456789">`.

### Grupa 3 — Adresy pocztowe / korespondencyjne

Wielopoziomowe wyszukiwanie:
- znacznik HTML `<address>`,
- atrybuty microdata `itemprop="address"`, `itemprop="streetAddress"`,
- klasy CSS zawierające słowa `address`, `contact`, `location`,
- kody pocztowe formatów PL (`00-000`), US (`90210`), UK (`SW1A 1AA`) jako kotwice do wyciągania kontekstu.

### Grupa 4 — Profile social media

Dopasowanie linków do 7 platform:

| Platforma | Wzorzec URL |
|---|---|
| Facebook | `facebook.com/` |
| Twitter / X | `twitter.com/` lub `x.com/` |
| Instagram | `instagram.com/` |
| LinkedIn | `linkedin.com/in/` lub `linkedin.com/company/` |
| YouTube | `youtube.com/channel/`, `/c/`, `/@` |
| GitHub | `github.com/<użytkownik>` |
| TikTok | `tiktok.com/@` |

### Grupa 5 — Linki (wewnętrzne i zewnętrzne)

Wszystkie tagi `<a href>` podzielone na:
- **wewnętrzne** — ten sam domain co scrapowana strona,
- **zewnętrzne** — inne domeny.

Limit: 100 linków każdego rodzaju na stronę.

---

## 5. Moduł 1 — Interfejs webowy

**Plik:** `interface/app.py`  
**Technologia:** Python 3.12, Flask 3.1, Gunicorn, Bootstrap 5.3  
**Port:** 5000

Interfejs jest **cienką warstwą komunikacyjną** — nie zawiera żadnej logiki scrapowania. Jego jedyne zadania to:

1. Renderowanie szablonów HTML dla użytkownika.
2. Przekazywanie żądań do silnika przez HTTP REST.
3. Wyświetlanie wyników pobieranych z silnika.

### Widoki aplikacji

| URL | Widok | Opis |
|---|---|---|
| `/` | Lista zadań | Wszystkie zadania z paskami postępu, auto-odświeżanie |
| `/jobs/new` | Nowe zadanie | Formularz: nazwa, lista URL-i, liczba procesów |
| `/jobs/<id>` | Szczegóły zadania | Status, postęp, czasy startu/ukończenia |
| `/jobs/<id>/results` | Wyniki | Zsumowane dane per grupa + widok per strona |
| `/health` | Health check | JSON ze statusem interfejsu i silnika |

### Komunikacja z silnikiem

```python
def _engine(method, path, **kwargs):
    url = ENGINE_URL + path          # http://engine:5001/...
    resp = requests.get(url, ...)    # wewnętrzna sieć Docker
    return resp.json(), None
```

Funkcja pomocnicza obsługuje błędy połączenia i zwraca czytelny komunikat do UI zamiast wyjątku.

---

> **📸 SCREEN 2** — Strona główna aplikacji (`http://localhost:5000`) — lista zadań (może być pusta)
>
> *Wstaw screenshot tutaj*

---

> **📸 SCREEN 3** — Formularz tworzenia nowego zadania (`/jobs/new`) z wpisanymi URL-ami
>
> *Wstaw screenshot tutaj*

---

## 6. Moduł 2 — Silnik scrapowania

**Pliki:** `engine/main.py`, `engine/scraper_engine.py`, `engine/parser.py`, `engine/db.py`  
**Technologia:** Python 3.12, Flask 3.1, aiohttp 3.11, BeautifulSoup4, pymongo  
**Port:** 5001

Silnik pełni dwie role:

1. **Serwer REST API** (`main.py`) — przyjmuje zadania od interfejsu, zwraca statusy i wyniki.
2. **Procesor zadań** (`scraper_engine.py`) — wykonuje właściwe scrapowanie wieloprocesowo i asynchronicznie.

### Endpointy REST API silnika

| Metoda | Ścieżka | Opis |
|---|---|---|
| `POST` | `/jobs` | Utwórz i uruchom nowe zadanie |
| `GET` | `/jobs` | Lista wszystkich zadań |
| `GET` | `/jobs/<id>` | Status jednego zadania |
| `GET` | `/jobs/<id>/results` | Wyniki + podsumowanie |
| `GET` | `/health` | Status + liczba dostępnych rdzeni CPU |

### Cykl życia zadania

```
POST /jobs (lista URL-i)
    │
    ├─► Zapis do MongoDB (status: "pending")
    │
    ├─► Odpowiedź 202 Accepted (natychmiast)
    │
    └─► Wątek w tle uruchamia scraper_engine.submit_job()
            │
            ├─► MongoDB: status → "running"
            │
            ├─► ProcessPoolExecutor (N procesów)
            │       └─► [każdy proces] asyncio.run() → aiohttp → BS4 → MongoDB
            │
            └─► MongoDB: status → "completed" / "failed"
```

---

> **📸 SCREEN 4** — Widok zadania w trakcie wykonywania (status "running", pasek postępu)
>
> *Wstaw screenshot tutaj*

---

## 7. Moduł 3 — Baza danych MongoDB

**Technologia:** MongoDB 7, pymongo 4.10  
**Port:** 27017  
**Dane:** Docker volume `projektrozproszone_mongo_data`

### Kolekcja `jobs` — zadania scrapowania

```json
{
  "job_id":       "550e8400-e29b-41d4-a716-446655440000",
  "name":         "Uczelnie techniczne",
  "urls":         ["https://www.agh.edu.pl/kontakt", "..."],
  "status":       "completed",
  "created_at":   "2026-06-09T10:00:00Z",
  "started_at":   "2026-06-09T10:00:01Z",
  "completed_at": "2026-06-09T10:00:18Z",
  "worker_count": 4,
  "progress":     { "total": 5, "processed": 5 },
  "error":        null
}
```

**Stany zadania:** `pending` → `running` → `completed` / `failed`

### Kolekcja `results` — wyniki scrapowania

```json
{
  "job_id":      "550e8400-...",
  "url":         "https://www.agh.edu.pl/kontakt",
  "title":       "Kontakt | AGH",
  "scraped_at":  "2026-06-09T10:00:05Z",
  "emails":      ["rektor@agh.edu.pl", "info@agh.edu.pl"],
  "phones":      ["+48 12 617 20 00", "12 617 35 00"],
  "addresses":   ["al. Mickiewicza 30, 30-059 Kraków"],
  "social_media": {
    "facebook":  ["https://www.facebook.com/AGHKrakow"],
    "youtube":   ["https://www.youtube.com/@AGHKrakow"],
    "linkedin":  ["https://www.linkedin.com/school/agh-university"]
  },
  "links": {
    "internal":  ["https://www.agh.edu.pl/wydzialy", "..."],
    "external":  ["https://erasmus.agh.edu.pl", "..."]
  }
}
```

### Indeksy

Skrypt `mongo/init.js` tworzy przy starcie kontenera:

| Kolekcja | Pole | Typ |
|---|---|---|
| `jobs` | `job_id` | unikalny |
| `jobs` | `created_at` | malejący (sortowanie) |
| `jobs` | `status` | rosnący (filtrowanie) |
| `results` | `job_id` | rosnący (wyszukiwanie) |
| `results` | `url` | rosnący |
| `results` | `job_id + url` | złożony |

---

> **📸 SCREEN 5** — MongoDB Compass — widok kolekcji `jobs` z dokumentami zadań
>
> *Wstaw screenshot tutaj*

---

> **📸 SCREEN 6** — MongoDB Compass — widok kolekcji `results` z wynikami scrapowania
>
> *Wstaw screenshot tutaj*

---

## 8. Przetwarzanie równoległe — multiprocessing i asyncio

To centralny element projektu realizowany w pliku `engine/scraper_engine.py`.

### Problem i rozwiązanie

Scrapowanie jest zadaniem **I/O-bound** (większość czasu to oczekiwanie na odpowiedź serwera). Samo `asyncio` wystarczyłoby dla jednego procesu, ale Python ma **GIL (Global Interpreter Lock)** — wątkowe przetwarzanie CPU nie skaluje się na wiele rdzeni. Rozwiązaniem jest połączenie obu mechanizmów:

- **`multiprocessing`** — omija GIL, każdy proces ma własną kopię interpretera Python i własny rdzeń CPU.
- **`asyncio`** — w ramach jednego procesu pozwala czekać na wiele odpowiedzi HTTP równocześnie bez blokowania.

### Schemat działania

```
submit_job(urls=[url0..url11], worker_count=4)
│
├─ _split(urls, 4)
│    ├─ chunk0 = [url0, url4, url8]
│    ├─ chunk1 = [url1, url5, url9]
│    ├─ chunk2 = [url2, url6, url10]
│    └─ chunk3 = [url3, url7, url11]
│
└─ ProcessPoolExecutor(max_workers=4)
     │
     ├─ Proces 0 ──► asyncio.run(_async_scrape_chunk([url0, url4, url8]))
     │                   ├─ GET url0  ──► BS4 ──► MongoDB
     │                   ├─ GET url4  ──► BS4 ──► MongoDB   } równolegle
     │                   └─ GET url8  ──► BS4 ──► MongoDB
     │
     ├─ Proces 1 ──► asyncio.run(_async_scrape_chunk([url1, url5, url9]))
     │                   └─ ...                              } równolegle
     │
     ├─ Proces 2 ──► asyncio.run(_async_scrape_chunk([url2, url6, url10]))
     │                   └─ ...
     │
     └─ Proces 3 ──► asyncio.run(_async_scrape_chunk([url3, url7, url11]))
                         └─ ...
```

### Kod — kluczowe fragmenty

**Podział URL-i i uruchomienie procesów:**

```python
def submit_job(job_id, urls, worker_count=None):
    worker_count = min(worker_count or cpu_count(), cpu_count(), len(urls))
    chunks = _split(urls, worker_count)              # równe porcje URL-i

    with ProcessPoolExecutor(max_workers=worker_count) as pool:
        futures = [
            pool.submit(_worker_process, chunk, job_id, mongo_uri)
            for chunk in chunks
        ]
        for fut in as_completed(futures):            # czeka na wszystkie
            ...
```

**Funkcja procesu-robotnika:**

```python
def _worker_process(urls, job_id, mongo_uri):
    os.environ["MONGO_URI"] = mongo_uri      # każdy proces: własne połączenie DB
    asyncio.run(_async_scrape_chunk(urls, job_id))   # własna pętla asyncio
```

**Równoległe pobieranie w jednym procesie:**

```python
async def _async_scrape_chunk(urls, job_id):
    semaphore = asyncio.Semaphore(MAX_CONCURRENCY)   # max 20 równocześnie
    async with aiohttp.ClientSession() as session:
        tasks = [_fetch_and_store(session, url, job_id, semaphore)
                 for url in urls]
        await asyncio.gather(*tasks)                 # wszystkie naraz
```

### Parametry wydajnościowe

| Parametr | Domyślnie | Efekt |
|---|---|---|
| `worker_count` | `cpu_count()` | Liczba procesów OS; auto = wszystkie rdzenie |
| `MAX_CONCURRENCY` | 20 | Max równoległych requestów HTTP w jednym procesie |
| `FETCH_TIMEOUT` | 15 s | Czas oczekiwania na odpowiedź serwera |

Przy 4 rdzeniach i 20 równoległych requestach silnik może obsługiwać jednocześnie do **80 aktywnych połączeń HTTP**.

---

> **📸 SCREEN 7** — Menadżer zadań / `htop` pokazujący wiele procesów Python podczas scrapowania
>
> *Wstaw screenshot tutaj*

---

## 9. Parsowanie danych — BeautifulSoup

**Plik:** `engine/parser.py`  
**Biblioteka:** BeautifulSoup4 z parserem `lxml`

Funkcja główna `parse_page(html, url)` zwraca słownik ze wszystkimi grupami danych:

```python
def parse_page(html: str, url: str) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    return {
        "url":          url,
        "title":        soup.find("title").get_text(),
        "emails":       extract_emails(soup, url),
        "phones":       extract_phones(soup),
        "addresses":    extract_addresses(soup),
        "social_media": extract_social_media(soup),
        "links":        extract_links(soup, url),
    }
```

### Przykład ekstrakcji adresów e-mail

```python
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")

def extract_emails(soup, base_url):
    found = set()
    # 1. Linki mailto:
    for tag in soup.find_all("a", href=re.compile(r"^mailto:", re.I)):
        found.add(tag["href"].split("mailto:")[-1].split("?")[0].lower())
    # 2. Regex po tekście:
    for match in _EMAIL_RE.finditer(soup.get_text(" ")):
        found.add(match.group().lower())
    return sorted(found)
```

---

## 10. Konteneryzacja Docker

### docker-compose.yml — zależności między serwisami

```yaml
services:
  mongo:      # startuje pierwszy
    healthcheck:
      test: ["CMD", "mongosh", "--eval", "db.adminCommand('ping').ok"]

  engine:     # startuje po mongo (condition: service_healthy)
    depends_on:
      mongo:
        condition: service_healthy

  interface:  # startuje po engine (condition: service_healthy)
    depends_on:
      engine:
        condition: service_healthy
```

Kolejność startu: `mongo` → `engine` → `interface`.  
Każdy kontener czeka aż poprzedni **faktycznie odpowiada** (nie tylko uruchomił się).

### Dockerfile silnika

```dockerfile
FROM python:3.12-slim
RUN apt-get install -y libxml2 libxslt1.1 curl   # curl dla health checka
COPY requirements.txt .
RUN pip install flask aiohttp beautifulsoup4 lxml pymongo gunicorn
CMD ["gunicorn", "--workers", "1", "--threads", "4", "main:app"]
```

### Persystencja danych

```yaml
volumes:
  mongo_data:    # Docker volume — dane przeżywają restart kontenerów
```

---

> **📸 SCREEN 8** — `docker compose up --build` w terminalu — budowanie obrazów
>
> *Wstaw screenshot tutaj*

---

> **📸 SCREEN 9** — `docker ps` pokazujący 3 kontenery ze statusem `healthy`
>
> *Wstaw screenshot tutaj*

---

## 11. Uruchomienie projektu

### Wymagania

- Docker Desktop (Windows/Mac/Linux) — https://www.docker.com/products/docker-desktop/
- Git

### Instrukcja

```bash
# 1. Sklonuj repozytorium
git clone https://github.com/Sakor0/projekt_przetwarzanie_rownolegle.git
cd projekt_przetwarzanie_rownolegle

# 2. Uruchom wszystkie kontenery
docker compose up --build

# 3. Otwórz przeglądarkę
#    http://localhost:5000
```

Przy pierwszym uruchomieniu Docker pobiera obraz MongoDB (~700 MB) — może zająć kilka minut.

### Weryfikacja działania

```bash
# Sprawdź status kontenerów
docker ps

# Health check (powinien zwrócić status ok dla obu serwisów)
curl http://localhost:5000/health

# Zatrzymanie (dane zostają w bazie)
docker compose down

# Zatrzymanie + usunięcie danych
docker compose down -v
```

---

## 12. Demonstracja działania

### Krok 1 — Otwórz aplikację

Wejdź na `http://localhost:5000`. Pojawi się lista zadań (początkowo pusta).

---

> **📸 SCREEN 10** — Strona główna — pusta lista zadań przy pierwszym uruchomieniu
>
> *Wstaw screenshot tutaj*

---

### Krok 2 — Utwórz nowe zadanie

Kliknij „Nowe zadanie" i wpisz:
- **Nazwa:** `Test — uczelnie`
- **URL-e:**
  ```
  https://www.agh.edu.pl/uczelnia/kontakt
  https://www.pw.edu.pl/Uczelnia/Kontakt
  https://quotes.toscrape.com
  http://books.toscrape.com
  http://example.com
  ```
- **Liczba procesów:** `2`

---

> **📸 SCREEN 11** — Wypełniony formularz nowego zadania przed kliknięciem „Uruchom"
>
> *Wstaw screenshot tutaj*

---

### Krok 3 — Obserwuj postęp

Po kliknięciu „Uruchom zadanie" strona zadania odświeża się automatycznie co 2.5 sekundy. Widać pasek postępu i licznik przetworzonych URL-i.

---

> **📸 SCREEN 12** — Zadanie w trakcie wykonywania (status "running", pasek postępu)
>
> *Wstaw screenshot tutaj*

---

### Krok 4 — Przeglądaj wyniki

Po ukończeniu kliknij „Pokaż wyniki". Strona wyników pokazuje:
- karty z łącznymi liczbami (emaile, telefony, adresy, strony),
- listy zdeduplikowanych danych per kategoria,
- podsumowanie per scrapowana strona.

---

> **📸 SCREEN 13** — Strona wyników — podsumowanie z licznikami dla wszystkich grup danych
>
> *Wstaw screenshot tutaj*

---

> **📸 SCREEN 14** — Strona wyników — rozwinięta lista znalezionych adresów e-mail
>
> *Wstaw screenshot tutaj*

---

> **📸 SCREEN 15** — Strona wyników — znalezione profile social media
>
> *Wstaw screenshot tutaj*

---

## 13. Wyniki scrapowania

### Przykładowe dane wydobyte ze strony uczelni

| Grupa danych | Przykład znaleziony | Źródło |
|---|---|---|
| E-mail | `rektor@agh.edu.pl` | `<a href="mailto:rektor@agh.edu.pl">` |
| Telefon | `+48 12 617 20 00` | tekst strony |
| Adres pocztowy | `al. Mickiewicza 30, 30-059 Kraków` | tag `<address>` |
| Social media | `facebook.com/AGHKrakow` | `<a href="https://www.facebook.com/AGHKrakow">` |
| Linki wewnętrzne | `https://www.agh.edu.pl/wydzialy` | `<a href="/wydzialy">` |

---

> **📸 SCREEN 16** — Widok szczegółowy wyników jednej ze scrapowanych stron
>
> *Wstaw screenshot tutaj*

---

## 14. Skalowanie systemu

Projekt jest zaprojektowany z myślą o skalowaniu na trzech poziomach:

### Poziom 1 — Więcej rdzeni CPU (jeden komputer)

Silnik automatycznie wykrywa liczbę rdzeni i uruchamia tyle procesów ile jest dostępnych. Użytkownik może też ręcznie ustawić liczbę procesów w formularzu.

```
1 komputer, 8 rdzeni → 8 procesów × 20 requestów = 160 równoległych połączeń
```

### Poziom 2 — Wiele instancji silnika

Dodanie load balancera (np. Nginx) przed wieloma instancjami silnika:

```yaml
# docker-compose.yml
engine:
  deploy:
    replicas: 4     # 4 instancje silnika
```

Każdy silnik łączy się z tym samym MongoDB — baza jest naturalnym punktem synchronizacji zadań.

### Poziom 3 — Klaster (wiele komputerów)

- Zastąpienie lokalnego MongoDB klastrem (MongoDB Atlas lub Replica Set)
- Uruchomienie kontenerów na wielu maszynach (Docker Swarm / Kubernetes)
- Zmiana `MONGO_URI` na connection string klastra

---

> **📸 SCREEN 17** — Endpoint `/health` (`http://localhost:5000/health`) — JSON ze statusem systemu i liczbą dostępnych rdzeni
>
> *Wstaw screenshot tutaj*

---

## 15. Podsumowanie

### Spełnienie wymagań projektowych

| Wymaganie | Realizacja |
|---|---|
| Pobieranie i selekcja danych z witryn | aiohttp + BeautifulSoup4 |
| Min. 4 grupy danych | 5 grup: email, telefon, adres, social media, linki |
| Wielowątkowość / wieloprocesowość | `multiprocessing.ProcessPoolExecutor` |
| Silnik z `multiprocessing` i `asyncio` | `scraper_engine.py` — każdy proces = własna pętla asyncio |
| Skalowanie na rdzenie | automatyczne `cpu_count()`, konfigurowalne |
| Parsowanie przez BeautifulSoup | `parser.py` — dedykowany moduł |
| Zapis do bazy danych | MongoDB 7, kolekcje `jobs` i `results` |
| Interfejs graficzny w Pythonie | Flask 3.1 + Bootstrap 5.3 |
| Min. 3 moduły w kontenerach | `interface`, `engine`, `mongo` — Docker Compose |

### Technologie

| Biblioteka / narzędzie | Wersja | Zastosowanie |
|---|---|---|
| Python | 3.12 | Język programowania |
| Flask | 3.1 | Web framework (UI i API silnika) |
| aiohttp | 3.11 | Asynchroniczne requesty HTTP |
| BeautifulSoup4 | 4.12 | Parsowanie HTML |
| lxml | 5.3 | Szybki parser HTML |
| pymongo | 4.10 | Sterownik MongoDB |
| gunicorn | 22.0 | Produkcyjny serwer WSGI |
| MongoDB | 7 | Baza danych dokumentów |
| Docker / Compose | — | Konteneryzacja i orchestracja |
| Bootstrap | 5.3 | Stylowanie interfejsu |

### Repozytorium kodu

**https://github.com/Sakor0/projekt_przetwarzanie_rownolegle**
