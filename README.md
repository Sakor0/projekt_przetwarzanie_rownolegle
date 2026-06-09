# Distributed Scraper — Dokumentacja projektu

Aplikacja do **rozproszonego scrapowania stron internetowych** zbudowana w Pythonie.
Pobiera, parsuje i zapisuje dane z witryn WWW według zdefiniowanego profilu danych,
korzystając z wieloprocesowości (`multiprocessing`), programowania asynchronicznego (`asyncio`)
oraz trzech oddzielnych kontenerów Docker.

---

## Spis treści

1. [Architektura systemu](#1-architektura-systemu)
2. [Struktura plików](#2-struktura-plików)
3. [Profil danych — co jest wydobywane](#3-profil-danych--co-jest-wydobywane)
4. [Jak działa silnik (multiprocessing + asyncio)](#4-jak-działa-silnik-multiprocessing--asyncio)
5. [Opis każdego pliku](#5-opis-każdego-pliku)
6. [Uruchomienie projektu](#6-uruchomienie-projektu)
7. [Interfejs webowy — jak używać](#7-interfejs-webowy--jak-używać)
8. [REST API silnika](#8-rest-api-silnika)
9. [Baza danych MongoDB](#9-baza-danych-mongodb)
10. [Zmienne środowiskowe](#10-zmienne-środowiskowe)
11. [Skalowanie](#11-skalowanie)
12. [Technologie](#12-technologie)

---

## 1. Architektura systemu

System składa się z **3 kontenerów Docker**, które komunikują się ze sobą przez sieć wewnętrzną Docker:

```
┌─────────────────────────────────────────────────────────────────┐
│                        Docker network                           │
│                                                                 │
│  ┌──────────────┐   HTTP REST   ┌──────────────┐               │
│  │              │ ────────────► │              │               │
│  │  INTERFACE   │               │    ENGINE    │               │
│  │  (Flask UI)  │               │  (Scraper)   │               │
│  │  port: 5000  │               │  port: 5001  │               │
│  │              │               │              │               │
│  └──────────────┘               └──────┬───────┘               │
│         ▲                              │ pymongo               │
│         │                              ▼                       │
│    Przeglądarka                ┌──────────────┐               │
│    użytkownika                 │    MONGO     │               │
│                                │  (MongoDB 7) │               │
│                                │  port: 27017 │               │
│                                └──────────────┘               │
└─────────────────────────────────────────────────────────────────┘
```

### Przepływ danych krok po kroku

```
1. Użytkownik wpisuje URL-e w przeglądarce (interface:5000)
         │
         ▼
2. Interface wysyła POST /jobs do Engine (engine:5001)
         │
         ▼
3. Engine zapisuje zadanie do MongoDB (status: pending)
         │
         ▼
4. Engine uruchamia ProcessPoolExecutor
   ┌─────┴───────────────────────────────┐
   │  Proces 0       Proces 1      Proces N   (N = liczba rdzeni CPU)
   │  asyncio.run()  asyncio.run()  asyncio.run()
   │  url0, url3...  url1, url4...  url2, url5...
   └─────┬───────────────────────────────┘
         │  (każdy proces: aiohttp pobiera strony równolegle)
         ▼
5. BeautifulSoup parsuje HTML → wydobywa 5 grup danych
         │
         ▼
6. Wyniki zapisywane do MongoDB (kolekcja: results)
         │
         ▼
7. Użytkownik przegląda wyniki w przeglądarce
```

---

## 2. Struktura plików

```
projekt-rozproszone/
│
├── docker-compose.yml          ← Definicja 3 kontenerów i ich konfiguracja
├── .env                        ← Zmienne środowiskowe (SECRET_KEY itp.)
│
├── engine/                     ── KONTENER 2: Silnik scrapowania ──
│   ├── Dockerfile              ← Obraz Docker dla silnika (Python 3.12)
│   ├── requirements.txt        ← Zależności: flask, aiohttp, bs4, pymongo
│   │
│   ├── main.py                 ← [PUNKT WEJŚCIA] Flask REST API silnika
│   ├── scraper_engine.py       ← [RDZEŃ] multiprocessing + asyncio
│   ├── parser.py               ← [PARSER] BeautifulSoup — 5 grup danych
│   └── db.py                   ← [BAZA] operacje na MongoDB
│
├── interface/                  ── KONTENER 1: Interfejs webowy ──
│   ├── Dockerfile              ← Obraz Docker dla UI (Python 3.12)
│   ├── requirements.txt        ← Zależności: flask, requests
│   │
│   ├── app.py                  ← [PUNKT WEJŚCIA] Flask web app
│   └── templates/
│       ├── base.html           ← Szablon bazowy (navbar, Bootstrap)
│       ├── index.html          ← Strona główna — lista zadań
│       ├── new_job.html        ← Formularz tworzenia nowego zadania
│       ├── job_detail.html     ← Szczegóły i status zadania
│       └── results.html        ← Wyniki scrapowania (5 grup)
│
└── mongo/                      ── KONTENER 3: Baza danych ──
    └── init.js                 ← Skrypt inicjalizacyjny MongoDB (indeksy)
```

---

## 3. Profil danych — co jest wydobywane

Z każdej scrapowanej strony silnik wydobywa **5 grup danych**:

| # | Grupa | Źródło w HTML | Przykład |
|---|-------|---------------|---------|
| 1 | **Adresy e-mail** | Linki `mailto:`, tekst strony (regex) | `kontakt@firma.pl` |
| 2 | **Numery telefonów** | Linki `tel:`, tekst strony (3 wzorce regex) | `+48 123 456 789` |
| 3 | **Adresy pocztowe** | Tag `<address>`, atrybuty `itemprop`, klasy CSS `address/contact/location`, kody pocztowe | `ul. Główna 1, 00-001 Warszawa` |
| 4 | **Profile social media** | Linki do: Facebook, Twitter/X, Instagram, LinkedIn, YouTube, GitHub, TikTok | `https://facebook.com/firma` |
| 5 | **Linki (wewnętrzne + zewnętrzne)** | Wszystkie tagi `<a href>` | podział na linki do tej samej domeny i zewnętrzne |

Wyniki per strona są zapisywane w MongoDB i wyświetlane w UI z podsumowaniem (łączne liczby wszystkich znalezionych danych).

---

## 4. Jak działa silnik (multiprocessing + asyncio)

To najważniejsza część projektu — **plik [engine/scraper_engine.py](engine/scraper_engine.py)**.

### Dlaczego oba naraz?

- **`multiprocessing`** — omija Python GIL, pozwala wykorzystać wiele rdzeni CPU. Każdy proces działa niezależnie.
- **`asyncio`** — w ramach jednego procesu pozwala równolegle czekać na odpowiedzi HTTP (I/O bound), bez blokowania.

### Schemat działania

```python
submit_job(job_id, urls, worker_count=4)
    │
    ├── dzieli urls na 4 części (chunks)
    │
    └── ProcessPoolExecutor(max_workers=4)
           │
           ├── Proces 0: _worker_process([url0, url4, url8, ...])
           │       └── asyncio.run(_async_scrape_chunk([...]))
           │               └── aiohttp.ClientSession
           │                     ├── GET url0  ─► BeautifulSoup ─► MongoDB
           │                     ├── GET url4  ─► BeautifulSoup ─► MongoDB
           │                     └── GET url8  ─► BeautifulSoup ─► MongoDB
           │
           ├── Proces 1: _worker_process([url1, url5, url9, ...])
           │       └── asyncio.run(...)  ← własna pętla asyncio
           │
           └── Proces 2: _worker_process([url2, url6, ...])
                   └── asyncio.run(...)  ← własna pętla asyncio
```

### Kluczowe zmienne konfiguracyjne

| Zmienna | Domyślnie | Znaczenie |
|---------|-----------|-----------|
| `FETCH_TIMEOUT` | `15` s | Maksymalny czas oczekiwania na odpowiedź serwera |
| `MAX_CONCURRENCY` | `20` | Max równoległych requestów w jednym procesie |
| `worker_count` | `cpu_count()` | Liczba procesów (auto = liczba rdzeni CPU) |

---

## 5. Opis każdego pliku

### `engine/parser.py` — Wydobywanie danych

Plik odpowiada **wyłącznie za parsowanie HTML**. Nie ma tu żadnej logiki sieciowej.

```python
parse_page(html, url)  →  dict z 5 grupami danych
```

Funkcje wewnętrzne:
- `extract_emails(soup, base_url)` — szuka `mailto:` i używa regex `\b[A-Za-z0-9._%+\-]+@...`
- `extract_phones(soup)` — 3 wzorce regex dla formatów PL/EU/US + `tel:` linki
- `extract_addresses(soup)` — szuka `<address>`, `itemprop`, klas CSS, kodów pocztowych
- `extract_social_media(soup)` — dopasowuje href do 7 platform (słownik platform→linki)
- `extract_links(soup, base_url)` — zwraca `{"internal": [...], "external": [...]}` (limit 100)

---

### `engine/db.py` — Baza danych

Każda funkcja **tworzy własne połączenie z MongoDB** (bezpieczne przy multiprocessing).

| Funkcja | Co robi |
|---------|---------|
| `create_job(...)` | Tworzy dokument zadania w kolekcji `jobs` |
| `get_job(job_id)` | Pobiera jeden dokument zadania |
| `list_jobs()` | Zwraca ostatnie 50 zadań (posortowane od najnowszych) |
| `update_job_status(job_id, status)` | Aktualizuje status + timestampy |
| `increment_progress(job_id)` | `$inc` na `progress.processed` (atomic) |
| `save_result(job_id, data)` | Zapisuje wyniki jednej strony do kolekcji `results` |
| `get_results(job_id)` | Zwraca wszystkie wyniki dla zadania |
| `get_results_summary(job_id)` | Agregacja MongoDB — sumy emaili/telefonów/adresów |
| `ensure_indexes()` | Tworzy indeksy przy starcie silnika |

---

### `engine/scraper_engine.py` — Rdzeń przetwarzania

| Funkcja | Proces | Co robi |
|---------|--------|---------|
| `submit_job(job_id, urls, worker_count)` | Główny | Dzieli URL-e, odpala ProcessPoolExecutor, czeka na wynik |
| `_worker_process(urls, job_id, mongo_uri)` | Worker | Punkt wejścia procesu-robotnika, woła `asyncio.run()` |
| `_async_scrape_chunk(urls, job_id)` | Worker (async) | Tworzy sesję aiohttp, odpala wszystkie fetch równolegle |
| `_fetch_and_store(session, url, job_id, sem)` | Worker (async) | Pobiera jedną stronę, parsuje, zapisuje do DB |
| `_split(lst, n)` | Główny | Dzieli listę na n równych części |

---

### `engine/main.py` — Flask REST API silnika

Silnik wystawia HTTP API na porcie `5001`. Interface komunikuje się z nim przez HTTP.

Po otrzymaniu POST `/jobs` — zadanie jest uruchamiane w **tle** (daemon thread), dzięki czemu odpowiedź HTTP wraca natychmiast (status 202 Accepted).

---

### `interface/app.py` — Flask Web UI

Interfejs jest **cienką warstwą** — tylko wywołuje silnik przez HTTP i renderuje szablony HTML.
Nie ma tu żadnej logiki scrapowania.

Funkcja pomocnicza `_engine(method, path, **kwargs)` opakowuje `requests` i obsługuje błędy połączenia.

---

### `interface/templates/`

| Plik | Widok |
|------|-------|
| `base.html` | Navbar + Bootstrap 5.3 + obsługa flash messages |
| `index.html` | Lista wszystkich zadań z paskami postępu; auto-odświeżanie co 3 s gdy zadanie działa |
| `new_job.html` | Formularz: nazwa, textarea z URL-ami (jeden na linię), liczba procesów |
| `job_detail.html` | Karty ze statystykami zadania; auto-odświeżanie co 2.5 s gdy zadanie działa |
| `results.html` | Zsumowane dane (emaile, telefony, adresy, social), podział per strona |

---

### `docker-compose.yml`

Definiuje 3 serwisy i ich zależności:

```
mongo  ←(healthcheck)─  engine  ←(healthcheck)─  interface
```

Każdy kontener startuje dopiero gdy poprzedni jest zdrowy (`condition: service_healthy`).

---

## 6. Uruchomienie projektu

### Wymagania

- [Docker Desktop](https://www.docker.com/products/docker-desktop/) (z Docker Compose)

### Krok po kroku

```bash
# 1. Przejdź do katalogu projektu
cd "projekt rozproszone"

# 2. Zbuduj obrazy i uruchom kontenery
docker compose up --build

# 3. Poczekaj aż wszystkie 3 kontenery będą healthy (~30 sekund przy pierwszym starcie)
#    Zobaczysz logi z engine, interface i mongo

# 4. Otwórz przeglądarkę
#    http://localhost:5000
```

### Zatrzymanie

```bash
docker compose down          # zatrzymuje kontenery
docker compose down -v       # zatrzymuje + usuwa dane MongoDB
```

### Sprawdzenie czy działa

```bash
# Health check interfejsu (zwraca też status silnika)
curl http://localhost:5000/health

# Health check samego silnika
curl http://localhost:5001/health
```

---

## 7. Interfejs webowy — jak używać

### Tworzenie zadania

1. Wejdź na `http://localhost:5000`
2. Kliknij **"Nowe zadanie"**
3. Wpisz nazwę zadania
4. Wklej URL-e do scrapowania (jeden na linię), np.:
   ```
   https://example.com
   https://example.org
   ```
5. Opcjonalnie wpisz liczbę procesów (domyślnie = liczba rdzeni CPU)
6. Kliknij **"Uruchom zadanie"**

### Śledzenie postępu

Strona zadania (`/jobs/<id>`) odświeża się automatycznie co 2.5 sekundy.
Widoczny pasek postępu pokazuje ile URL-i zostało już przetworzonych.

### Przeglądanie wyników

Po ukończeniu zadania kliknij **"Pokaż wyniki"**. Strona wyników pokazuje:
- Podsumowanie (łączna liczba emaili, telefonów, adresów, stron)
- Zdeduplikowane listy dla każdej grupy danych
- Szczegółowy widok per strona z licznikami

---

## 8. REST API silnika

Silnik dostępny jest bezpośrednio pod `http://localhost:5001` (np. do testów curl).

### `POST /jobs` — Utwórz zadanie

```bash
curl -X POST http://localhost:5001/jobs \
  -H "Content-Type: application/json" \
  -d '{
    "name": "Test scraping",
    "urls": ["https://example.com", "https://example.org"],
    "worker_count": 2
  }'
```

Odpowiedź (202 Accepted):
```json
{
  "job_id": "550e8400-e29b-41d4-a716-446655440000",
  "name": "Test scraping",
  "status": "pending",
  "urls": ["https://example.com", "https://example.org"],
  "worker_count": 2,
  "progress": {"total": 2, "processed": 0},
  "created_at": "2026-06-03T12:00:00Z"
}
```

### `GET /jobs` — Lista zadań

```bash
curl http://localhost:5001/jobs
```

### `GET /jobs/<job_id>` — Status zadania

```bash
curl http://localhost:5001/jobs/550e8400-e29b-41d4-a716-446655440000
```

### `GET /jobs/<job_id>/results` — Wyniki

```bash
curl http://localhost:5001/jobs/550e8400-e29b-41d4-a716-446655440000/results
```

Odpowiedź zawiera trzy klucze: `job`, `summary`, `results`.

### `GET /health` — Health check

```bash
curl http://localhost:5001/health
# {"status": "ok", "workers_available": 8}
```

---

## 9. Baza danych MongoDB

### Kolekcja `jobs`

Każde zadanie to jeden dokument:

```json
{
  "job_id": "550e8400-...",
  "name": "Moje zadanie",
  "urls": ["https://example.com"],
  "status": "completed",
  "created_at": "2026-06-03T12:00:00Z",
  "started_at": "2026-06-03T12:00:01Z",
  "completed_at": "2026-06-03T12:00:15Z",
  "worker_count": 4,
  "progress": {"total": 10, "processed": 10},
  "error": null
}
```

Możliwe statusy: `pending` → `running` → `completed` / `failed`

### Kolekcja `results`

Jeden dokument na scrapowaną stronę:

```json
{
  "job_id": "550e8400-...",
  "url": "https://example.com",
  "title": "Example Domain",
  "scraped_at": "2026-06-03T12:00:05Z",
  "emails": ["info@example.com"],
  "phones": ["+48 123 456 789"],
  "addresses": ["ul. Główna 1, 00-001 Warszawa"],
  "social_media": {
    "facebook": ["https://facebook.com/example"],
    "linkedin": ["https://linkedin.com/company/example"]
  },
  "links": {
    "internal": ["https://example.com/about"],
    "external": ["https://other.com"]
  },
  "error": null
}
```

### Dostęp do MongoDB z zewnątrz

MongoDB jest dostępna na porcie `27017`. Możesz użyć **MongoDB Compass** (GUI):
- Connection string: `mongodb://localhost:27017`
- Baza danych: `scraper`

---

## 10. Zmienne środowiskowe

### Silnik (`engine`)

| Zmienna | Domyślnie | Opis |
|---------|-----------|------|
| `MONGO_URI` | `mongodb://mongo:27017/scraper` | URI połączenia z MongoDB |
| `ENGINE_PORT` | `5001` | Port API silnika |
| `FETCH_TIMEOUT` | `15` | Timeout pobierania strony (sekundy) |
| `MAX_CONCURRENCY` | `20` | Max równoległych requestów w jednym procesie |

### Interfejs (`interface`)

| Zmienna | Domyślnie | Opis |
|---------|-----------|------|
| `ENGINE_URL` | `http://engine:5001` | Adres silnika |
| `INTERFACE_PORT` | `5000` | Port interfejsu webowego |
| `SECRET_KEY` | `supersecret-...` | Klucz Flask (zmień na produkcji!) |

Zmienne ustawia się w pliku `.env` lub bezpośrednio w `docker-compose.yml`.

---

## 11. Skalowanie

### Więcej rdzeni CPU (ten sam komputer)

Silnik automatycznie używa wszystkich dostępnych rdzeni CPU. Jeśli Docker ma przydzielone np. 8 rdzeni, silnik uruchomi do 8 procesów równolegle.

### Więcej instancji interfejsu

```yaml
# docker-compose.yml
interface:
  deploy:
    replicas: 3
```

### Wiele instancji silnika (klaster)

Możliwe przez dodanie load balancera (np. Nginx) przed wieloma kontenerami `engine`.
Każdy silnik łączy się z tym samym MongoDB — baza danych jest wspólnym punktem synchronizacji.

```
Nginx (load balancer)
    ├── engine_1:5001
    ├── engine_2:5001
    └── engine_3:5001
         └── (wszystkie) → MongoDB
```

### Klaster MongoDB (produkcja)

Zastąp `image: mongo:7` klastrem MongoDB Atlas lub Replica Set.
Wystarczy zmienić `MONGO_URI` na connection string klastra.

---

## 12. Technologie

| Biblioteka | Wersja | Zastosowanie |
|-----------|--------|-------------|
| Python | 3.12 | Język programowania |
| Flask | 3.1 | Web framework (UI i API silnika) |
| aiohttp | 3.11 | Asynchroniczne pobieranie stron |
| BeautifulSoup4 | 4.12 | Parsowanie HTML |
| lxml | 5.3 | Parser HTML (backend dla bs4, szybszy niż html.parser) |
| pymongo | 4.10 | Sterownik MongoDB |
| gunicorn | 22.0 | Produkcyjny serwer WSGI |
| MongoDB | 7 | Baza danych dokumentów |
| Docker / Compose | — | Konteneryzacja i orchestracja |
| Bootstrap | 5.3 | Stylowanie interfejsu |

### Standardowe biblioteki Pythona (bez instalacji)

- `multiprocessing` — procesy robocze, ProcessPoolExecutor
- `asyncio` — pętle zdarzeń w procesach robotników
- `concurrent.futures` — ProcessPoolExecutor, as_completed
- `re` — wyrażenia regularne (emaile, telefony, kody pocztowe)
- `threading` — uruchamianie zadań w tle w silniku
- `uuid` — generowanie unikalnych ID zadań
