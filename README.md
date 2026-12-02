<div align="center">
  <img src="assets/branding/swistak-banner.jpeg" alt="Świstak — lokalny rejestr rachunków z OCR i AI" width="960">

  <h1>Świstak</h1>
  <p><strong>Twoje rachunki. Twój komputer. Twoja kontrola.</strong></p>
  <p>Lokalna aplikacja do porządkowania rachunków, odczytu dokumentów PDF i skanów oraz analizy danych przez AI uruchamianą na własnym komputerze.</p>
  <p><a href="#najważniejsze-możliwości">Możliwości</a> · <a href="#szybki-start">Instalacja</a> · <a href="#jak-to-działa">Obsługa</a> · <a href="#prywatność-i-bezpieczeństwo">Prywatność</a> · <a href="#licencja">Licencja</a></p>
</div>

---

> **W przygotowaniu: [Świstak Linux Beta 0.1.0 Beta 1](docs/LINUX_BETA.md).**
> Pakiet źródłowy (tar.gz) z instalatorem zależności i lokalnym startem.
> Nie jest to jeszcze niezależny od Pythona instalator systemowy.

> **Status: wersja rozwojowa.** Rejestr, import PDF, odczyt OCR, analiza przez lokalną Ollamę oraz języki PL/EN są już dostępne w kodzie. Nie ma jeszcze instalatora przeznaczonego dla użytkowników końcowych. Przed przetwarzaniem ważnych dokumentów zadbaj o kopię zapasową.

## Najważniejsze możliwości

| Obszar | Co potrafi Świstak? |
| --- | --- |
| **Rejestr rachunków** | Zapisuje dane dostawcy, kwotę, kategorię, daty i pozostałe informacje w lokalnej bazie **SQLite**. Osobna zakładka **Faktury** pokazuje zapisane rekordy w tabeli: sortowanie, wyszukiwanie, filtr statusu, suma widocznych i otwieranie do edycji. |
| **Pulpit i statystyki** | Pulpit pokazuje należności i rozliczenie miesiąca. Statystyki zestawiają wydatki według okresu, kategorii i dostawcy oraz pozwalają zmienić podstawę dat z miesiąca usługi na faktyczną płatność. |
| **Archiwum PDF** | Przechowuje niezmienione oryginały, używa **SHA-256** do kontroli integralności i wykrywa ponowny import identycznego dokumentu. |
| **Kopie zapasowe** | **Plik → Utwórz kopię zapasową… / Przywróć kopię zapasową…**: ZIP z migawką SQLite, PDF-ami, wzorcami z historią i ustawieniami. Manifest SHA-256, kontrola przed przywróceniem i zachowanie poprzedniego katalogu. |
| **Wyczyszczenie danych** | **Plik → Wyczyść bazę danych…**: usunięcie faktur, archiwum PDF, własnych kategorii i wzorców po obowiązkowym backupie ZIP, sprawdzeniu jego integralności, wpisaniu frazy potwierdzającej i końcowym ostrzeżeniu. Ustawienia języka i modelu pozostają. |
| **PDF i OCR** | Odczytuje warstwę tekstową PDF albo rozpoznaje skany przez **Tesseract** lub **lokalny model vision** (Ollama). Pozwala również zaznaczać i odczytywać fragment dokumentu. |
| **Kody QR** | Lokalnie dekoduje QR na stronach PDF, rozpoznaje wybrane polskie formaty płatności i umożliwia przeniesienie kwoty i konta do formularza po osobnym potwierdzeniu. |
| **Lokalna AI** | Analizuje tekst rachunku przez **Ollamę** i proponuje wartości pól formularza. |
| **Kontrola użytkownika** | Waliduje strukturę odpowiedzi AI i wybrane pola. **Dopiero człowiek zatwierdza dane i zapisuje rachunek.** |
| **Interfejs** | PySide6 / Qt, ciemny motyw, kreator faktur oraz **Moje faktury**, **Plan rachunków**, **Historia**, **Agent AI** i **Ustawienia** w głównym oknie. Języki polski i angielski przełączane bez restartu. |

**Technologie:** Python · PySide6 / Qt · SQLite · pdfplumber · pypdfium2 · Tesseract OCR · ZXing-C++ · Ollama.

> **W testach: [Świstak Linux Beta — samodzielny pakiet binarny](docs/LINUX_BINARY_BETA.md).**
> To eksperymentalny pakiet PyInstaller dla Linuxa, uruchamiany bez
> instalowania Pythona i `.venv`. Nie jest jeszcze oficjalnym wydaniem;
> do publicznej dystrybucji wymagany jest przegląd licencji binarnych.
## Szybki start

Wymagania: **Python 3.11+**, Git oraz zależności z [requirements.txt](requirements.txt). Świstak jest obecnie uruchamiany z kodu źródłowego.

### Linux

Na Ubuntu/Debian zainstaluj Tesseract z językami polskim i angielskim:

```bash
sudo apt install tesseract-ocr tesseract-ocr-pol tesseract-ocr-eng
```

Następnie:

```bash
git clone https://github.com/DarkZachi83/Swistak.git
cd Swistak
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
./uruchom.sh
```

Na innych dystrybucjach skorzystaj z własnego menedżera pakietów. **Poppler nie jest wymagany** do standardowego odczytu OCR.

### Windows

Zainstaluj Python, Git i Tesseract OCR z polskimi danymi językowymi. Tesseract musi być dostępny w `PATH`. W PowerShell:

```powershell
git clone https://github.com/DarkZachi83/Swistak.git
cd Swistak
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

### Lokalny model AI — opcjonalny

Do ręcznej obsługi rachunków **nie trzeba uruchamiać Ollamy**. Aby używać zakładki **Analiza AI**, zainstaluj ją osobno, pobierz lokalny model i sprawdź jego dostępność:

```bash
ollama pull gemma3:4b
ollama list
```

Model `gemma3:4b` jest modelem testowym; wymagania pamięci i szybkość działania zależą od komputera. Domyślny model można skonfigurować w menu **Ustawienia**.

Przy krótszych fakturach Świstak używa okna do **8 192 tokenów**. Dla dłuższego tekstu może poprosić Ollamę o **16 384 tokenów**, jeśli model obsługuje taki kontekst. Przy tym samym modelu i ustawieniach podwojenie okna może wymagać około dwukrotnie więcej pamięci na samą pamięć podręczną kontekstu (KV cache). Całkowite użycie RAM i VRAM zależy też od rozmiaru modelu. Przy małym zapasie VRAM Ollama może przenieść część obliczeń na CPU, co wydłuża analizę. [Dokumentacja kontekstu Ollamy](https://docs.ollama.com/context-length)

## Analiza faktury: obrazy stron + odczytany tekst

Po imporcie PDF lokalny model z funkcją **vision** analizuje obrazy
wszystkich stron faktury, uwzględniając układ tabel, nagłówki i wyróżnienia.
**Tekst odczytu** (warstwa PDF, Tesseract lub OCR modelem) jest przekazywany
modelowi jako materiał pomocniczy i niezależnie sprawdza każdy dowód.
Analiza działa też bez odczytu, ale wtedy sugestie wymagają ręcznego
potwierdzenia z oryginalnym PDF-em.

- **Model tekstowy** (bez obsługi obrazów): gdy Ollama odrzuci obrazy,
  Świstak automatycznie analizuje odczytany tekst i informuje o tym.
- **Za duże obrazy** dla okna kontekstu: najpierw ponowna próba
  z mniejszymi obrazami, dopiero potem sam tekst.
- **Porównanie dowodów** toleruje różnice OCR (polskie znaki, odstępy,
  przecinek/kropka, pojedyncze błędne litery), ale cyfry kwot, dat i kont
  muszą się zgadzać dokładnie.

Obowiązuje limit **6 stron PDF**. Świstak nie pomija kolejnych stron po
cichu i nie wysyła faktur do chmury. Obrazy powstają tymczasowo w pamięci
operacyjnej. Limit czasu analizy (60–1800 s, domyślnie 300 s) ustawisz
w **Ustawieniach**.

### Składniki faktury

Faktury rozliczeniowe (gaz, prąd) mają tabelę opłat: paliwo lub energię,
abonament, opłaty dystrybucyjne. Analiza AI odczytuje je w karcie
**SKŁADNIKI**, sprawdza każdy wiersz z tekstem dokumentu i porównuje sumę
z „Razem” faktury. Składniki zapisują się razem z fakturą.
[Szczegóły](docs/SKLADNIKI_FAKTURY.md).

### OCR lokalnym modelem

W **Ustawieniach → Odczyt OCR i analiza AI** wybierz silnik OCR dla stron
bez warstwy tekstowej:

| Silnik | Działanie |
| --- | --- |
| **Automatycznie** (domyślnie) | Tesseract, a gdy go brak lub nic nie odczytał — lokalny model vision |
| **Tylko Tesseract** | Dotychczasowe zachowanie |
| **Tylko lokalny model** | Model Ollamy z obsługą obrazów (np. `gemma3:4b`) przepisuje strony |

Gdy wybrany model rozumie tylko tekst (np. `qwen3:8b`), Świstak nie wysyła
mu obrazów i otwiera poradnik **„Wybrany model nie widzi obrazów faktury”**.
Poradnik proponuje model już zainstalowany albo gotowe polecenie instalacji
dopasowane do pamięci komputera. W Ustawieniach przy nazwie modelu widać,
czy „widzi obrazy”.

Strony przepisane przez model są oznaczone **OCR modelu AI**. Dowód
potwierdzony wyłącznie takim odczytem dostaje osobne ostrzeżenie, bo
nie jest to niezależna kontrola. Szczegóły: [OCR lokalnym modelem](docs/OCR_MODEL_LOKALNY.md).

## Analiza AI — DANE i AGENT

**Wybór modelu w Ustawieniach:** otwórz **Ustawienia → Konfiguruj**.
Zamiast samego pola tekstowego znajdziesz edytowalną listę modeli Ollamy
oraz przycisk **Szukaj modeli lokalnych…**. Wyszukiwarka przegląda
standardowe lokalizacje (Ollama, LM Studio, Hugging Face, llama.cpp,
GPT4All). Możesz dodatkowo kliknąć **Wskaż katalog…**, wybrać własny
folder i wyłączyć skan standardowych lokalizacji. Świstak zapamiętuje
ostatnio wskazany katalog po zapisaniu ustawień.
Lista **Dostępne w Ollamie** umożliwia bezpośredni wybór modelu.
Pliki w zakładce **Znalezione na dysku** są tylko informacją —
trzeba je udostępnić Ollamie, zanim będzie można nimi analizować faktury.
Wyszukiwanie jest lokalne i nie pobiera ani nie kopiuje wag.
[Instrukcja wyszukiwania modeli](docs/MODELE_LOKALNE.md).

Przycisk **Szukaj modeli lokalnych…** w karcie **AGENT** wyświetla nazwy modeli dostępnych w uruchomionej Ollamie oraz osobno modele GGUF i wpisy magazynów znalezione w znanych katalogach (mechanizm inspirowany AI Bobrem). **Tylko modele z listy lokalnego API Ollamy można od razu wybrać**. Wybrany model jest zapamiętywany w ustawieniach; skan dysku nie uruchamia modeli, nie pobiera ich ani nie wysyła faktur przez sieć. Modele z LM Studio, Hugging Face i innych źródeł wymagają uprzedniego udostępnienia ich Ollamie.

W karcie **DANE** pod tabelą znajduje się pasek pracy Agenta. Podczas generowania przez Ollamę pokazuje animację bez sztucznych procentów i rzeczywisty etap (przygotowanie → odpowiedź Ollamy → walidacja); po sukcesie pokazuje 100%. Zatrzymanie lub błąd wyłącza pasek. 

Zakładka **Analiza AI** dzieli prawy panel na dwie karty: **DANE** (tabela pól, komentarze, walidacja, przyciski akcji i przycisk INFO) oraz **AGENT** (model Ollama, wybrany wzorzec i wskazówki). Podwójne kliknięcie kolumny **Komentarz** umożliwia edycję wskazówki konkretnego pola. Wskazówki te służą do przygotowania wzorca przy jego późniejszym zatwierdzaniu — nie zmieniają w locie polecenia bieżącej analizy.

## Kategorie i porządek w statystykach

W zakładce **Analiza AI → DANE** oraz w **Edycji danych** przycisk wyboru/dodawania kategorii otwiera listę istniejących pozycji z liczbą przypisanych faktur. Nowa nazwa otrzymuje podpowiedzi o podobnych kategoriach; ich przypadkowe dublowanie jest blokowane, a świadome stworzenie podobnej wymaga osobnego potwierdzenia. Opcja **Scal duplikaty…** pozwala przenieść przypisania z błędnej kategorii do właściwej, po potwierdzeniu. Operacja jest transakcyjna w SQLite; oryginalne faktury i kwoty nie są zmieniane. Podstawowych kategorii nie można wycofać. Scalanie jest blokowane, jeśli zapisany wzorzec nadal wskazuje kategorię źródłową — taki wzorzec trzeba najpierw zaktualizować. Przed scalaniem rzeczywistych danych wykonaj kopię całego katalogu danych po zamknięciu Świstaka.

## Jak to działa

1. **Importuj PDF** — dokument trafia do prywatnego archiwum, a Świstak pokazuje jego podgląd.
2. **Uruchom analizę AI** — w etapie **Analiza AI** kliknij **Analizuj fakturę przez AI**. Świstak **sam odczyta tekst dokumentu** (warstwa PDF albo OCR), a potem poprosi lokalny model o propozycje pól, porównując obraz faktury z odczytanym tekstem. **Odczyt tekstu (OCR) jest wymagany do prawidłowego działania programu** — gdy się nie uda, Świstak wyjaśni, jak zainstalować Tesseract albo włączyć OCR lokalnym modelem. Odczytany tekst zobaczysz w karcie **TEKST**. Przy bardzo długiej fakturze zaznacz fragment na podglądzie i kliknij **Analizuj zaznaczony fragment**.
3. **Opcjonalnie kod QR** — w karcie **DANE** kliknij **Odczytaj QR**, sprawdź wyświetlone dane i świadomie przenieś kwotę oraz numer konta.
4. **Edytuj dane** — przenieś zatwierdzone propozycje do etapu **Edycja danych**, porównaj z PDF i popraw wartości. Pola można także wypełnić ręcznie, bez Ollamy.
5. **Zatwierdź fakturę** — w etapie **Faktura** sprawdź podsumowanie i kliknij **Zapisz fakturę**. Wróć do zapisanej faktury przez **Moje faktury** w menu bocznym. W **Dokumentach** znajdziesz listę wszystkich PDF-ów.
6. **Opcjonalnie ucz Świstaka** — po zapisie wybierz **Utwórz wzorzec faktury**. Sprawdź proponowany JSON z regułami i zatwierdź go osobno. Kolejne faktury będą rozpoznawane po NIP-ie sprzedawcy, nazwie i układzie, a Gemma dostanie zatwierdzone wskazówki. Zapis wzorca **nigdy nie jest automatyczny**.

Obraz wyświetla się z lokalnego pliku
`assets/about/swistak-o-programie.jpeg` (gdy jest dostępny) lub domyślnie
`assets/branding/swistak-banner.jpeg`. Obrazy są w formacie JPEG; okno
zachowuje ostrość również na ekranach HiDPI.
[Opis implementacji](docs/OKNO_O_PROGRAMIE.md).

Dokumentacja wzorców: **[Inteligentne wzorce faktur — JSON i nauka na poprawkach](docs/WZORCE_FAKTUR.md)**.

Więcej informacji: [odczyt QR](docs/KODY_QR.md) · [analiza przez Ollamę](docs/ETAP_3_OLLAMA.md) · [PDFium i OCR](docs/PDFIUM_OCR_BENCHMARK.md) · [języki](docs/JEZYKI.md).

## Prywatność i bezpieczeństwo

- **Dokumenty i baza danych pozostają lokalnie** — nie są przesyłane na GitHub.
- Analiza AI korzysta z **lokalnej usługi Ollama**. Brak modelu nie powoduje automatycznego wysłania rachunku do chmury.
- Archiwum przechowuje oryginalne PDF-y bez modyfikacji i weryfikuje je za pomocą SHA-256.
- **Kopie zapasowe** są dostępne w menu **Plik**. Świstak używa API backupu SQLite, kopiuje prywatne PDF-y i wzorce, a przed przywróceniem kontroluje SHA-256, spójność SQLite i powiązania z dokumentami. Oryginalny katalog pozostaje obok pod nazwą Swistak-przed-przywroceniem-….
- **Kopie ZIP nie są szyfrowane.** Trzymaj je w chronionym katalogu lub zaszyfrowanym nośniku, poza katalogiem danych Świstaka. Regularnie próbnie przywracaj kopię na odrębnych danych testowych. Szczegóły: [Kopie zapasowe — instrukcja](docs/KOPIE_ZAPASOWE.md).
- Nie publikuj prawdziwych rachunków, plików bazy ani zrzutów pokazujących prywatne dane finansowe.

| System | Domyślny katalog danych |
| --- | --- |
| Linux | `~/.local/share/Swistak/` lub `$XDG_DATA_HOME/Swistak/` |
| Windows | `%LOCALAPPDATA%\Swistak\` |
| macOS | `~/Library/Application Support/Swistak/` |

Katalog można zmienić zmienną `SWISTAK_DATA_DIR`. Ustawienia interfejsu i modelu AI zapisywane są oddzielnie od SQLite.

## Czyszczenie wszystkich danych

**Plik → Wyczyść bazę danych…** otwiera ostrzeżenie o nieodwracalnym
usunięciu faktur, dokumentów PDF, własnych kategorii i wzorców. Operacja
**wymaga wykonania nowej, kompletnej kopii ZIP poza katalogiem danych**.
Świstak weryfikuje możliwość odzyskania tej kopii, żąda wpisania
specjalnej frazy i jeszcze jednego potwierdzenia. Dopiero wtedy tworzy
nową pustą bazę z kategoriami fabrycznymi i usuwa starą zawartość.
Ustawienia języka i domyślnego modelu Ollama są zachowane. Kopia ZIP
**nie jest szyfrowana** i pozostaje poza katalogiem aplikacji.
W razie błędu podczas podmiany program próbuje przywrócić poprzedni katalog;
jeśli nie uda się usunąć starego katalogu po sukcesie, poinformuje o tym
użytkownika.

## Testowanie i rozwój

Na Linuxie uruchom **oddzielną bazę testową**:

```bash
./uruchom.sh --test
```

Skrypt działa również w katalogach `git worktree`, które nie mają własnego `.venv`: może wykorzystać środowisko Pythona z głównego drzewa Git. **Bez flagi `--test` aplikacja używa standardowej bazy użytkownika.**

Testy automatyczne:

```bash
QT_QPA_PLATFORM=offscreen .venv/bin/python -m unittest discover -s testy -v
```

Dokumentacja projektu: [plan etapów](docs/PLAN.md) · [dobór modelu z pomocą AI Bobra](docs/WYBOR_MODELU_AI_BOBR.md) · [okno „O programie”](docs/OKNO_O_PROGRAMIE.md).

Wybór lokalnego modelu można wspomóc projektem [AI Bóbr](https://github.com/DarkZachi83/Bobr); **AI Bóbr nie jest obowiązkową zależnością Świstaka**.

## Licencja

Copyright © 2026 **Rafał Zacharski**.

Aktualny kod jest udostępniany na warunkach **[PolyForm Noncommercial 1.0.0](LICENSE)**. To licencja *source-available* dopuszczająca określone zastosowania niekomercyjne — **nie** licencja open source zatwierdzona przez OSI. Użytkowanie komercyjne wymaga odrębnej zgody/licencji właściciela praw.

**Świstak Home / Business** to planowany model dystrybucji, a nie obecnie gotowe edycje ani opublikowany cennik. Wcześniejsze wersje udostępnione na **GPL-3.0-only** zachowują dotychczasowe warunki.

Szczegóły: [model licencjonowania](docs/LICENCJONOWANIE.md) · [licencje zależności](THIRD_PARTY_LICENSES.md) · [rejestr zależności](licencje/rejestr.json).

## Świstak AI Core 1.0 — wdrożona architektura

[Dokumentacja AI Core 1.0 — etapy 0–8](docs/ai_core/README.md).
Agent hybrydowy, lokalna Ollama, cztery opcjonalne role specjalistów,
Tool Gateway (12 kontrolowanych narzędzi odczytu), finanse SQLite,
Plan i Historia są już w kodzie. **Implementacja i automatyczna regresja
AI Core 1.0 są ukończone; lokalny odbiór i wydanie produkcyjne to
odrębne kroki.**

**Rozwój interfejsu:** [plan GUI](docs/PLAN_ROZWOJU_GUI.md) i [scenariusz odbioru](docs/ODBIOR_SWISTAKA.md).
Moduły są dostępne w głównym oknie, a skróty `Alt+1`–`Alt+9` odpowiadają
kolejności menu bocznego. Przed wydaniem pozostał odbiór na rzeczywistych rachunkach.
