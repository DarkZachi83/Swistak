# OCR lokalnym modelem i tryb hybrydowy analizy

**Data:** 02.12.2026 · **Gałąź:** `feat/ocr-model-lokalny`

## Problem

Przed zmianą:

1. Zakładka **Analiza AI** zawsze działała w trybie obrazu, a polecenie dla
   modelu wprost wykluczało tekst OCR. Odczyt (także ręcznie poprawiony)
   nie trafiał do modelu.
2. Model bez obsługi obrazów nie działał wcale. Ollama odrzucała żądanie
   i nie było przejścia na tekst.
3. OCR wykonywał wyłącznie Tesseract. Bez niego (częste na Windowsie)
   skan nie dawał się odczytać, choć program zakłada pracę z lokalnym AI.
4. Dowód z obrazu musiał wystąpić w OCR znak w znak. Jeden brakujący
   polski znak w odczycie Tesseracta odrzucał pole.

## Rozwiązanie

### Tryb hybrydowy (`uslugi/analiza_ai_core.py`, `uslugi/analiza_llm.py`)

- Model vision dostaje obrazy stron **oraz** tekst odczytu, oznaczony jako
  pomocniczy i niezaufany. Przy rozbieżności rozstrzyga obraz.
- `VisionRejected` (HTTP 400/500/501 przy żądaniu z obrazami) przełącza
  analizę na sam tekst (`AnalizaModelu.zrodlo == "tekst_awaryjny"`).
  Bez odczytu użytkownik dostaje wskazówkę, by najpierw odczytać PDF.
- `ExtractionContextExceeded` w trybie obrazu: ponowna próba z obrazami
  1100 px, potem sam tekst.
- Specjalista `extractor` bez wizji oddaje zadanie modelowi głównemu.

### OCR modelem (`uslugi/ocr_llm.py`, `uslugi/odczyt_pdf.py`)

- `OllamaProvider.transcribe_image` przepisuje jedną stronę lub
  zaznaczenie (temperatura 0, bez schematu i narzędzi). Ucięta odpowiedź
  (`done_reason == "length"`) jest błędem, a nie cichym skrótem strony.
- `odczytaj_pdf(..., silnik_ocr="auto" | "tesseract" | "model")`.
  Metoda strony `ocr_ai` trafia do nagłówka `=== STRONA n (metoda: ocr_ai) ===`.
- Anulowanie przerywa trwające połączenie z Ollamą (`OcrModelem.anuluj`).

### Weryfikacja dowodów (`znajdz_dowod`)

Kolejność: dokładnie → tolerancyjnie (diakrytyki, myślniki, odstępy,
separatory liczb) → w przybliżeniu (podobieństwo ≥ 0,86, dowód ≥ 12 znaków).
Przy dopasowaniu przybliżonym **wartość musi wystąpić także w znalezionym
fragmencie odczytu**, nie tylko w cytacie modelu. Dzięki temu inna cyfra
kwoty jest zawsze odrzucana. Strony `ocr_ai` są sprawdzane na końcu, a dowód
znaleziony tylko na nich ma komunikat „Potwierdzone tylko przez OCR modelu AI”.

### Limity

- Koszt obrazu w kontekście zależy od architektury z `/api/show`:
  Gemma 3 to stałe 256 tokenów, Qwen-VL łaty 28×28 px, pozostałe
  dotychczasowe 1024. Po odpowiedzi nadal sprawdzamy `prompt_eval_count`.
- Limit czasu analizy jest ustawiany w Ustawieniach (`ai_timeout_s`,
  60–1800 s, domyślnie 300 s).

### Ustawienia (`settings.json`)

| Klucz | Wartości | Domyślnie |
| --- | --- | --- |
| `ocr_engine` | `auto`, `tesseract`, `model` | `auto` |
| `ocr_model` | nazwa modelu Ollamy; pusta = model główny | `""` |
| `ai_timeout_s` | 60–1800 | `300` |

## Testy

`testy/test_ocr_model_lokalny.py` zawiera 31 testów na danych syntetycznych,
bez prawdziwej Ollamy. Do odbioru lokalnego pozostaje test z prawdziwą
Ollamą: `gemma3:4b` (vision) i dowolny model tekstowy, skan bez warstwy
tekstowej, z Tesseractem i bez niego.
