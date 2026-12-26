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
2. W **Dyskach** wybierz dysk systemowy albo osobną partycję i sprawdź UUID. Przy istniejących bibliotekach skorzystaj z [procedury odzyskania](docs/RECOVERY.md). Podczas nowej instalacji panel utworzy brakujące katalogi aplikacji w wybranym punkcie montowania.
3. W **Stronie startowej nginx** kliknij **Zainstaluj nginx i stronę** lub **Zainstaluj stronę startową**. Domyślnie strona odpowiada przez HTTP na porcie 80. W przypadku istniejącej witryny porównaj konfiguracje. Nigdy nie usuwaj działającego proxy, aby zwolnić port.
4. W **Immich** lub **Seafile** kliknij **Zainstaluj**. W oknie aplikacji skonfiguruj porty, autostart i administratora Seafile. Konto Immich załóż podczas pierwszego otwarcia w zaufanej sieci. OnlyOffice korzysta ze wspólnego JWT z Seafile. Do testów użyj osobnych, pustych katalogów.
5. Sprawdź **Tailscale**, **SSH** i **Sambę**. W **Ustawieniach systemowych** znajdziesz tryb uruchamiania. Motywy strony i panelu możesz zmienić niezależnie.
6. Zlecenia instalacji i aktualizacji mają własne konsole. Historię odczytasz w **Diagnostyce**. Wykonaj kopię na oddzielnym dysku i sprawdź jej odtworzenie przed aktualizacją.

**Uwaga** ZIP generowany w zakładce **Instalacja** zawiera konfigurację aplikacji i jawne hasła. Nie służy do instalacji wtyczki. Każde generowanie tworzy nowe sekrety. Zachowaj osobną prywatną kopię rzeczywistych plików .env.

## Wybór dysku i usuwanie samej aplikacji

Immich oraz Seafile z OnlyOffice mają **wspólny wybór miejsca na dane**. Docker sam przechowuje obrazy i warstwy kontenerów. Poniższe ustawienie wskazuje miejsce dla bibliotek, baz i plików potrzebnych do odzyskiwania.

| Wybór | Gdzie kliknąć | Katalog danych |
| --- | --- | --- |
| Dysk systemowy | **Immich**, **Seafile** lub **Dyski i pamięć masowa → Użyj dysku systemowego** | `/srv/server-manager-data` |
| Osobny dysk | **Dyski i pamięć masowa → Zamontuj bez formatowania** lub **Wybierz jako dysk danych** | Domyślnie `/srv/archive` |

Przy wyborze dysku systemowego porównaj urządzenie, UUID i wolne miejsce. Zatwierdź przyciskiem **Potwierdź dysk systemowy**. Wtyczka tworzy katalog na partycji Debiana bez zmiany partycji ani fstab. Zdjęcia i pliki będą zużywać miejsce potrzebne również do pracy systemu. Wykonuj kopie na innym nośniku, zwłaszcza przed reinstalacją Debiana. Gdy brakuje wybranego dysku zewnętrznego, wtyczka blokuje zapis do jego katalogu.

### Jak usunąć aplikację i zmienić dysk

1. Sprawdź kopię bibliotek i baz na osobnym nośniku. Pobierz **prywatny ZIP** z karty każdej aplikacji.
2. W zakładce zainstalowanej aplikacji wybierz **Usuń tylko aplikację → Usuń aplikację i zachowaj dane**. Wtyczka usuwa kontenery, jednostkę systemd, aktywną konfigurację Compose i .env oraz nieużywane obrazy właściwej aplikacji. Dla Seafile usuwa też własne niezmienione proxy. Pozostawia biblioteki, konta, bazy, wolumeny, współdzielone obrazy i prywatną konfigurację w `.server-manager`. Dostępne są też lokalne kopie w `/var/backups/server-manager`. Zachowaj je w poufności.
3. Aby zmienić wspólny dysk, wykonaj krok 2 dla obu zainstalowanych aplikacji. Samo zatrzymanie kontenerów lub pozostawienie aktywnych plików projektu blokuje zmianę. Wybierz **Zmień dysk danych** lub otwórz **Dyski i pamięć masowa**. Wskaż lokalizację z tabeli. Dla osobnej partycji zaznacz **Używaj jako głównego dysku danych** i sprawdź montowanie przy starcie.
4. **Zmiana wyboru nie kopiuje danych.** Na pustym dysku możesz wykonać nową instalację. Aby wrócić do wcześniejszej biblioteki, wybierz dysk z kompletnymi danymi i użyj **Odzyskaj istniejącą instalację**. Zachowaj ukryty katalog `.server-manager`. Poprzedni UUID i ścieżkę znajdziesz w zakładce Dyski.
5. Przy danych z Immich v3 odtwórz dotychczasową wersję, sprawdź zdjęcia i dopiero potem użyj **Sprawdź przejście na v4**. Zmiana dysku nie uruchamia migracji aplikacji ani PostgreSQL.

## Immich od zera i przejście na v4

### Pusty dysk

1. W **Dyski i pamięć masowa** wybierz dysk danych i potwierdź jego UUID. Otwórz **Immich → Zainstaluj Immich**.
2. Ustaw port, autostart, nazwę bazy i użytkownika PostgreSQL. Możesz zostawić wartości domyślne. Puste pole hasła bazy wygeneruje losowe hasło. Własne hasło powinno mieć co najmniej 12 znaków z liter i cyfr.
3. Kliknij **Zainstaluj**. Panel utworzy katalogi, pliki `/etc/server-manager/stacks/immich/compose.yaml` i `.env` oraz usługę systemd. Nowa instalacja korzysta z Immich v4 i PostgreSQL 19. Postęp zobaczysz w konsoli.
4. Otwórz Immich w zaufanej sieci i załóż pierwsze konto administratora. Zachowaj jego e-mail i hasło oddzielnie od hasła PostgreSQL.
5. Wróć do **Immich → Co zachować na wypadek awarii? → Pobierz prywatny ZIP**. Zapisz go w zaszyfrowanym miejscu poza serwerem. Zawiera rzeczywiste pliki projektu, jawne hasła i instrukcję z wersją, portem i UUID. Podobny eksport jest w zakładce **Seafile**. Bibliotekę, dokumenty i zrzut bazy zabezpiecz osobno.

### Machine Learning i błąd 500 przy wyszukiwaniu

Jeśli w logu ML widzisz nasłuch na 2283, a wyszukiwanie inteligentne zwraca HTTP 500, zaktualizuj wtyczkę i otwórz **Procesy → Immich → Sprawdź Machine Learning**. Potwierdź sprawdzenie i ewentualną naprawę. Wynik zobaczysz w dzienniku zadania.

Panel sprawdza z kontenera serwera adres `http://immich-machine-learning:3003/ping`. Jeśli usługa odpowie, panel pozostawi ją bez zmian. W razie braku odpowiedzi w rozpoznanej, działającej instalacji zapisze kopię Compose, odtworzy wyłącznie ML z lokalnego obrazu i powtórzy test. Zachowa bibliotekę, bazę, .env i autostart.

W nowych instalacjach port z formularza określa adres dostępny z sieci domowej. Wewnątrz Dockera [domyślne porty Immich](https://docs.immich.app/install/environment-variables/#ports) to 2283 dla serwera i 3003 dla ML. Portu ML nie trzeba otwierać na hoście. Jeżeli korzystasz ze zdalnego ML, sprawdź swój adres w administracji Immich.

Po naprawie ponów wyszukiwanie. Jeśli brakuje wyników dla części zdjęć, sprawdź w administracji Immich kolejkę wyszukiwania inteligentnego i uruchom zadania dla brakujących elementów. Pierwsze użycie może wymagać pobrania modelu.

### Masz zdjęcia i bazę po reinstalacji Debiana

Wybierz stary dysk **bez formatowania** i kliknij **Immich → Odzyskaj istniejącą instalację**. Do odzyskania wystarczą kompletne katalogi `immich/library` i `immich/postgres` w obsługiwanym układzie oraz poprzednie dane konfiguracyjne. Wpisz je w formularzu lub użyj **Mam stary .env (opcjonalnie)**. Panel odtworzy oba pliki. Szczegóły znajdziesz w [instrukcji odzyskiwania](docs/RECOVERY.md).

**Pozostaw pole wersji puste.** Po uruchomieniu samej bazy panel odczyta ostatni wpis z tabeli `public.version_history` i pobierze tę dokładną wersję Immich. Wpisany numer lub kanał, np. `v3`, musi zgadzać się z historią. Jeśli stary plik `.env` zawiera błędny numer, wyczyść pole po imporcie. Przy braku wiarygodnego wpisu panel zablokuje start. Sprawdź wtedy nazwę bazy, dostęp do historii i kopię zapasową.

### Odzyskiwanie Seafile i OnlyOffice

Wybierz **Seafile → Odzyskaj istniejącą instalację**. Jeśli panel pokazuje oba numery wersji, pozostaw pola puste. Jeżeli brakuje jednego numeru, wpisz tylko ten z poprzedniej instalacji. Sprawdź podsumowanie przed potwierdzeniem. Wczytaj dotychczasowy plik `.env` albo podaj brakujące hasła baz i klucze JWT w formularzu. [Instrukcja odzyskiwania](docs/RECOVERY.md#odzyskiwanie-seafile-i-onlyoffice) opisuje obsługiwane wersje.

### Działające Immich v3 z PostgreSQL 14

**Aktualizuj** pozostaje w bieżącej serii. Dopiero poniższa procedura zmienia wersję główną. Przejrzyj [zmiany w Immich v4](https://immich.app/blog/v4-migration) i [zasady wykonywania kopii](https://docs.immich.app/administration/backup-and-restore/).

1. Sprawdź odtwarzanie kopii zdjęć i bazy na osobnej maszynie. Pobierz prywatny ZIP. Zaktualizuj aplikację mobilną do v3 lub v4 i zaplanuj przerwę. Zapewnij internet do pobrania obrazów oraz modeli.
2. W **Immich → Przejście na Immich v4** kliknij **Sprawdź przejście na v4**. Odczytaj docelową wersję, UUID, lokalizację kopii i ostrzeżenia. Sprawdzenie nie zatrzymuje aplikacji.
3. Wybierz **Przejdź do Immich v4** i wpisz `IMMICH V4`. Panel pobierze obrazy, wstrzyma zapisy, zapisze konfigurację i zrzut SQL z sumą SHA-256 w `/var/backups/server-manager/`, a następnie uruchomi v4.0.1 z PostgreSQL 14. Zrzut nie obejmuje zdjęć. Dla rozpoznanego projektu z pulpitu wtyczka przejmie autostart przez systemd. Stare pliki zostaną na miejscu. Nie uruchamiaj ponownie projektu z pulpitu.
4. Sprawdź logowanie, oryginały, miniatury, wyszukiwanie, telefon i dostęp przez proxy. Pobierz nowy ZIP. Przy błędzie sprawdź konsolę i logi kontenerów. Po rozpoczęciu zmiany schematu nie cofaj samego obrazu.
5. **Opcjonalnie** wykonaj oddzielną próbę po weryfikacji v4. Wybierz **Sprawdź migrację bazy → Aktualizuj PostgreSQL do 19** i wpisz `POSTGRES 19`. Panel ponownie wykona kopię i użyje obrazu migracyjnego. Poczekaj na przebudowę indeksów i sprawdź wyszukiwanie. Zachowaj `14.bak` i niezależną kopię danych.

Automatyczna migracja obejmuje rozpoznane projekty o standardowym układzie czterech usług. Zmodyfikowany Compose, inne obrazy bazy, dodatkowe katalogi lub niezgodne dane wymagają indywidualnej weryfikacji. Wydanie przeszło testy na symulowanych kontenerach. Przed zastosowaniem na działającym serwerze przećwicz migrację na kopii.

## Zasilanie i czas

Otwórz **Procesy → Zasilanie i czas**. Harmonogram jest domyślnie wyłączony. Panel pokazuje czas i strefę serwera. Przed ustawieniem planu sprawdź datę i synchronizację w przeglądzie Cockpita.

1. W sekcji **Włączanie** wybierz godzinę i dni tygodnia, np. 07:00 od poniedziałku do piątku. Kliknij **Zapisz harmonogram** i potwierdź. Sprawdź datę alarmu RTC w panelu.
2. Pierwszą próbę wykonaj przy serwerze. Ustaw sam start za 10 minut, zamknij bezpiecznie aplikacje i wyłącz system, pozostawiając zasilanie. [Start po całkowitym wyłączeniu (S5)](https://man7.org/linux/man-pages/man8/rtcwake.8.html) zależy od BIOS/UEFI i sprzętu. Gdy serwer nie wystartuje, użyj przycisku zasilania i sprawdź opcje RTC w BIOS/UEFI.
3. Po udanej próbie ustaw docelowe **Włączanie** i **Wyłączanie**. Dni wyłączenia wybierasz osobno. Po północy wybierz dzień następny. Zostaw co najmniej 5 minut na zamknięcie. Wyłączenie bez zaplanowanego startu wymaga później ręcznego włączenia lub Wake on LAN.
4. Aby zatrzymać plan, wyłącz oba przełączniki i zapisz. Wyłączenie planu usuwa własny alarm wtyczki. Alarmy innych programów pozostają bez zmian.

Timer systemd działa również po zamknięciu przeglądarki. Pomija spóźnione wyłączenia, pierwsze 5 minut od rozruchu, zadania wtyczki, próbę SSH i wyłączenie bez potwierdzonego alarmu, gdy zaplanowano start. Zakończ wcześniej inne prace na serwerze. W czasie zmiany zegara brakująca godzina jest pomijana, a powtórzona wykonywana tylko raz.

### Jak uruchomić serwer przez Wake on LAN

1. Podłącz serwer przewodem Ethernet i pozostaw pod zasilaniem. W BIOS/UEFI sprawdź Wake on LAN, Power On by PCI-E oraz oszczędzanie energii ErP. Nazwy zależą od modelu.
2. W **Zasilanie i czas → Wake on LAN** włącz przełącznik odpowiedniej karty. Zmiana zapisuje tryb karty i przywraca go po restarcie. Jeśli po aktualizacji brakuje narzędzia, wykonaj `sudo apt-get install ethtool` w terminalu Cockpita.
3. Rozwiń **Jak włączyć serwer przez Wake on LAN?** i skopiuj gotowe polecenie na drugi komputer przed wyłączeniem serwera.
4. Na Macu z Homebrew wykonaj raz [`brew install wakeonlan`](https://formulae.brew.sh/formula/wakeonlan), a na drugim Debianie `sudo apt install wakeonlan`. Po wyłączeniu serwera użyj w tej samej sieci lokalnej skopiowanego polecenia [wakeonlan](https://manpages.debian.org/trixie/wakeonlan/wakeonlan.1.en.html). Zawiera adres rozgłoszeniowy i MAC konkretnej karty.
5. Na telefonie w tej samej sieci Wi-Fi wpisz w aplikacji Wake on LAN podany w panelu MAC, adres rozgłoszeniowy i port UDP 9. Wyślij Magic Packet. Poza domem potrzebujesz włączonego urządzenia w domowej sieci, które wyśle pakiet.

## OnlyOffice i błąd Cannot GET

W **Seafile → Diagnostyka OnlyOffice** sprawdź wynik „Strona edytora dokumentów OnlyOffice”. Podwójne `/onlyoffice/onlyoffice/` w przekierowaniu może powodować HTTP 404 mimo działającego `api.js`.

Nowe instalacje i eksporty mają poprawiony szablon. Aktualizacja samej wtyczki zachowuje istniejące pliki nginx. Jeśli masz wcześniejsze proxy wtyczki, wykonaj kopię pliku `/etc/nginx/sites-available/server-manager-seafile.conf` poza katalogami nginx. W bloku `location ^~ /onlyoffice/` zachowaj ścieżkę w jednym nagłówku. Odpowiednie dwie linie powinny wyglądać tak

```nginx
proxy_set_header X-Forwarded-Host $http_host/onlyoffice;
proxy_set_header X-Forwarded-Prefix "";
```

Zachowaj końcowy ukośnik w `proxy_pass` dla edytora.

### OnlyOffice otwiera plik, ale nie może zapisać zmian

**Najpierw pobierz lokalną kopię z okna ostrzeżenia i sprawdź jej zawartość.** Poprawka trasy nie przywróci automatycznie wcześniejszych zmian.

W tym samym bloku `server` przed `location ^~ /onlyoffice/` dodaj poniższą regułę, jeśli jej brakuje. Wykorzystuje ona domyślny wewnętrzny port Seafile. W razie zmiany portu użyj adresu z `location /`. W tej regule `proxy_pass` kończy się numerem portu, aby Seahub otrzymywał pełną ścieżkę.

```nginx
    location = /onlyoffice/editor-callback/ {
        proxy_pass http://127.0.0.1:18080;
        proxy_http_version 1.1;
        proxy_set_header Host $http_host;
        proxy_set_header X-Forwarded-Host $http_host;
        proxy_set_header X-Forwarded-Proto $sm_forwarded_proto;
        proxy_set_header X-Forwarded-Prefix "";
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_read_timeout 3600s;
        proxy_send_timeout 3600s;
    }
```

Porównaj konfigurację z [pełnym szablonem](templates/nginx/seafile-onlyoffice.conf.example). Po zapisaniu zmian wykonaj `sudo nginx -t && sudo systemctl reload nginx`. W **Seafile → Diagnostyka OnlyOffice** sprawdź „Trasę powiadomień o zapisie do Seafile”. Diagnostyka sprawdza regułę w pliku aktywnej witryny wtyczki z domyślnym portem 18080. Przy własnym proxy sprawdź regułę ręcznie. Aby potwierdzić zapis, dopisz zdanie w kopii pliku, zapisz, zamknij edytor i po kilkunastu sekundach ponownie otwórz kopię z biblioteki.

## Aktualizacja, diagnostyka i odinstalowanie wtyczki

Aby zaktualizować **samą wtyczkę Procesy**, skopiuj [blok instalacyjny](#blok-instalacyjny) i przed uruchomieniem zamień w nim `sudo bash scripts/install.sh` na `sudo bash scripts/update.sh`. Po zakończeniu zaloguj się ponownie do Cockpita. Aktualizacja wtyczki zachowuje konfigurację i wersje aplikacji.

W menu po lewej wybierz **Immich** lub **Seafile**. Karta pokazuje stan, wersję, kontenery i ich logi. W przypadku instalacji zarządzanej przez tę wtyczkę wybierz **Aktualizuj** i sprawdź komunikat przed potwierdzeniem.

W przypadku wcześniejszych, rozpoznanych projektów z pulpitu użyj **Aktualizuj Immich** albo **Aktualizuj Seafile**. Potwierdź przez **Pobierz i aktualizuj**. Postęp widać w konsoli zadania. Używany jest dotychczasowy kanał obrazu, np. v3 albo 13.0-latest. Tagi przypięte do konkretnej wersji, w tym OnlyOffice 8.1.0.1, pozostają przypięte. Panel sprawdza UUID, katalogi, wersje i zgodność usług oraz zapisuje prywatną kopię plików Compose i .env. Bazy i ich obrazy pozostają bez zmian. Zatrzymany projekt zostaje zatrzymany.

Przed aktualizacją zabezpiecz osobno biblioteki i bazy. Polecenia kontrolne na serwerze to `sudo python3 /usr/local/lib/server-manager/backend/cli.py immich verify-update` i analogicznie `seafile verify-update`. Sprawdzają wcześniejsze projekty bez pobierania obrazów. Dla nowych instalacji panel korzysta z dołączonych szablonów, a dla Immich sprawdza najnowsze wydanie w tej samej linii poprawek. Do zmiany z v3 na v4 użyj [osobnego planu migracji](#działające-immich-v3-z-postgresql-14).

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
