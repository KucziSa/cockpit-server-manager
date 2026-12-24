# Procesy dla Cockpita na Debianie 13

Wersja do prób na oddzielnej maszynie. Stan testów znajdziesz w [TESTING.md](TESTING.md), a ograniczenia w [KNOWN_ISSUES.md](KNOWN_ISSUES.md).

## Pobieranie i instalacja

Wybierz **jedną** z poniższych metod. Potrzebujesz Debiana 13 (x86_64), dostępu do internetu i konta z uprawnieniami `sudo`. GitHub udostępnia [najnowsze wydanie](https://github.com/KucziSa/cockpit-server-manager/releases/latest) bez logowania.

| Co masz na serwerze? | Od czego zacząć? |
| --- | --- |
| Świeży Debian bez Cockpita | [Konsola serwera lub SSH](#debian-bez-cockpita) |
| Działający Cockpit | [Terminal w przeglądarce](#mam-już-cockpit) |
| Cockpit z zakładką **Pliki** i paczka pobrana na komputer | [Przeciąganie plików](#przesyłanie-plików-z-komputera) |

### Debian bez Cockpita

Zaloguj się w konsoli Debiana lub połącz się z serwerem przez SSH. Na Macu możesz w tym celu otworzyć Terminal i wpisać `ssh LOGIN@ADRES_SERWERA`, podstawiając nazwę użytkownika Debiana i adres IP serwera.

Na serwerze wykonaj [blok instalacyjny](#blok-instalacyjny). Instalator sam doinstaluje Cockpit i brakujące narzędzia oraz włączy `cockpit.socket`. Po zakończeniu wyświetli adres panelu.

### Mam już Cockpit

Otwórz `https://ADRES_SERWERA:9090`, zaloguj się na konto Debiana i wybierz **Terminal** w lewym menu. Wklej poniższy blok bezpośrednio w tym terminalu. Możesz wykonać całą instalację w przeglądarce, bez SSH i pobierania plików na swój komputer. Instalator wykorzysta istniejący Cockpit.

### Blok instalacyjny

Skopiuj cały blok razem z nawiasami. Polecenia pobiorą najnowszą paczkę do osobnego katalogu i sprawdzą jej sumę SHA-256. W razie błędu pobierania lub weryfikacji instalacja zatrzyma się przed rozpakowaniem.

```bash
(
  set -e
  sudo apt-get update
  sudo apt-get install -y ca-certificates curl
  workdir="$(mktemp -d)"
  cd "$workdir"
  base="https://github.com/KucziSa/cockpit-server-manager/releases/latest/download"
  curl -fsSLO "$base/server-manager.tar.gz"
  curl -fsSLO "$base/server-manager.tar.gz.sha256"
  sha256sum -c server-manager.tar.gz.sha256
  tar -xzf server-manager.tar.gz
  cd plugin
  sudo bash scripts/install.sh
)
```

Po komunikacie o pomyślnej instalacji przejdź do [pierwszego uruchomienia](#pierwsze-uruchomienie).

### Przesyłanie plików z komputera

**Czy wystarczy przeciągnąć ZIP do Cockpita?** Nie. [Cockpit Files obsługuje przeciąganie plików](https://cockpit-project.org/blog/cockpit-331.html), ale samo przesłanie archiwum nie uruchamia instalatora. Wtyczka **Procesy** wymaga też zainstalowania narzędzi i usług systemowych. Pomiń archiwa **Source code (zip)** i **Source code (tar.gz)**, które GitHub tworzy automatycznie.

1. Na komputerze pobierz [server-manager.tar.gz](https://github.com/KucziSa/cockpit-server-manager/releases/latest/download/server-manager.tar.gz) oraz [server-manager.tar.gz.sha256](https://github.com/KucziSa/cockpit-server-manager/releases/latest/download/server-manager.tar.gz.sha256). Zachowaj oryginalne nazwy i pozostaw archiwum spakowane. Jeśli Safari je rozpakowało, wyłącz automatyczne otwieranie pobranych plików i pobierz je ponownie.
2. W Cockpicie otwórz **Pliki** i w swoim katalogu domowym utwórz pusty folder `procesy-instalacja`. Jeśli nie widzisz zakładki **Pliki**, skorzystaj z [terminala Cockpita](#mam-już-cockpit).
3. Otwórz nowy folder i przeciągnij do niego oba pliki z Findera lub użyj przycisku przesyłania. Poczekaj na zakończenie przesyłania.
4. Wybierz **Terminal** w Cockpicie i na tym samym koncie wykonaj poniższe polecenia.

```bash
(
  set -e
  cd "$HOME/procesy-instalacja"
  sha256sum -c server-manager.tar.gz.sha256
  tar -xzf server-manager.tar.gz
  cd plugin
  sudo bash scripts/install.sh
)
```

## Pierwsze uruchomienie

Otwórz `https://ADRES_SERWERA:9090/server-manager`. Zastąp `ADRES_SERWERA` adresem IP Debiana. Jeśli Cockpit był już otwarty, wyloguj się i zaloguj ponownie. W lewym menu znajdziesz **Narzędzia → Procesy**.

Paczka zawiera szablony Compose. Przy pierwszej instalacji Immich lub Seafile na czystym Debianie panel skonfiguruje [stabilne repozytorium Dockera](https://docs.docker.com/engine/install/debian/) i pobierze przez APT Docker Engine oraz wtyczkę Compose. Istniejący sprawny silnik i działające polecenie `docker compose` pozostają bez zmian.

1. Włącz dostęp administracyjny w Cockpicie. Wybierz **Instalacja**. Tam znajdziesz instrukcję, kopię pakietu oraz opcjonalny generator osobnego zestawu Compose i .env.
2. W **Dyskach** sprawdź UUID i montowanie osobnego dysku. Przy istniejących bibliotekach skorzystaj z [procedury odzyskania](docs/RECOVERY.md). Podczas nowej instalacji panel utworzy brakujące katalogi aplikacji w wybranym punkcie montowania.
3. W **Stronie startowej nginx** kliknij **Zainstaluj nginx i stronę** lub **Zainstaluj stronę startową**. Domyślnie strona odpowiada przez HTTP na porcie 80. W przypadku istniejącej witryny porównaj konfiguracje. Nigdy nie usuwaj działającego proxy, aby zwolnić port.
4. W **Immich** lub **Seafile** kliknij **Zainstaluj**. W oknie aplikacji skonfiguruj porty, autostart i administratora Seafile. Konto Immich załóż podczas pierwszego otwarcia w zaufanej sieci. OnlyOffice korzysta ze wspólnego JWT z Seafile. Do testów użyj osobnych, pustych katalogów.
5. Sprawdź **Tailscale**, **SSH** i **Sambę**. W **Ustawieniach systemowych** znajdziesz tryb uruchamiania. Motywy strony i panelu możesz zmienić niezależnie.
6. Zlecenia instalacji i aktualizacji mają własne konsole. Historię odczytasz w **Diagnostyce**. Wykonaj kopię na oddzielnym dysku i sprawdź jej odtworzenie przed aktualizacją.

**Uwaga** ZIP generowany w zakładce **Instalacja** zawiera konfigurację aplikacji i jawne hasła. Nie służy do instalacji wtyczki. Każde generowanie tworzy nowe sekrety. Zachowaj osobną prywatną kopię rzeczywistych plików .env.

## Aktualizacja, diagnostyka i odinstalowanie wtyczki

Aby zaktualizować **samą wtyczkę Procesy**, skopiuj [blok instalacyjny](#blok-instalacyjny) i przed uruchomieniem zamień w nim `sudo bash scripts/install.sh` na `sudo bash scripts/update.sh`. Po zakończeniu zaloguj się ponownie do Cockpita. Aktualizacja wtyczki zachowuje konfigurację i wersje aplikacji.

W menu po lewej wybierz **Immich** lub **Seafile**. Karta pokazuje stan, wersję, kontenery i ich logi. W przypadku instalacji zarządzanej przez tę wtyczkę wybierz **Aktualizuj** i sprawdź komunikat przed potwierdzeniem.

W przypadku wcześniejszych, rozpoznanych projektów z pulpitu użyj **Aktualizuj Immich** albo **Aktualizuj Seafile**. Potwierdź przez **Pobierz i aktualizuj**. Postęp widać w konsoli zadania. Używany jest dotychczasowy kanał obrazu, np. v3 albo 13.0-latest. Tagi przypięte do konkretnej wersji, w tym OnlyOffice 8.1.0.1, pozostają przypięte. Panel sprawdza UUID, katalogi, wersje i zgodność usług oraz zapisuje prywatną kopię plików Compose i .env. Bazy i ich obrazy pozostają bez zmian. Zatrzymany projekt zostaje zatrzymany.

Przed aktualizacją zabezpiecz osobno biblioteki i bazy. Polecenia kontrolne na serwerze to `sudo python3 /usr/local/lib/server-manager/backend/cli.py immich verify-update` i analogicznie `seafile verify-update`. Sprawdzają wcześniejsze projekty bez pobierania obrazów. Dla nowych instalacji panel korzysta z dołączonych szablonów, a dla Immich sprawdza najnowsze wydanie w tej samej linii poprawek. Zmiana głównej wersji wymaga planu migracji.

Polecenia poniżej uruchamiaj w rozpakowanym katalogu `plugin`, w którym znajduje się folder `scripts`.

- Diagnostyka systemu i wtyczki — `sudo bash scripts/doctor.sh`
- Odinstalowanie samej wtyczki z zachowaniem aplikacji i danych — `sudo bash scripts/uninstall.sh`

## Budowanie paczki ze źródeł

W katalogu repozytorium zawierającym ten plik README wykonaj `python3 scripts/package.py`. Archiwum powstanie w `dist/server-manager.tar.gz`.

## Dokumentacja projektu

- [AGENTS.md](./AGENTS.md) — zasady pracy dla agentów AI
- [SPECIFICATION.md](./SPECIFICATION.md) — pełna specyfikacja funkcjonalna
- [ARCHITECTURE.md](./ARCHITECTURE.md) — architektura i sieć Seafile/OnlyOffice/Tailscale
- [SECURITY.md](./SECURITY.md) — model bezpieczeństwa i ochrony danych
- [DECISIONS.md](./DECISIONS.md) — decyzje architektoniczne (ADR)
- [TESTING.md](./TESTING.md) — testy jednostkowe, bezpieczeństwa i integracyjne
- [PROJECT_STATE.md](./PROJECT_STATE.md) / [TASKS.md](./TASKS.md) / [HANDOFF.md](./HANDOFF.md) — bieżący stan projektu
