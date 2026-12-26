# DECISIONS.md — Rejestr decyzji architektonicznych (ADR)

## v0.4.4 — Machine Learning w Immich

Zachowujemy zgodność z IMMICH_PORT we wcześniejszych plikach .env. W Compose nadpisujemy port nasłuchu oddzielnie dla każdej usługi. Port 3003 pozostaje wewnętrzny. Naprawa wymaga potwierdzenia, poprawnego UUID, rozpoznanego szablonu i zgodności lokalnego obrazu z działającym kontenerem.

## v0.4.3 — Otwieranie i zapis dokumentów OnlyOffice

OnlyOffice 8.1 składa przekierowanie z X-Forwarded-Host oraz X-Forwarded-Prefix. Zachowujemy ścieżkę w pierwszym nagłówku i usuwamy drugi. Reguła dokładna dla /onlyoffice/editor-callback/ przekazuje pełne URI do Seahub. Pozostałe żądania pod /onlyoffice/ obsługuje Document Server. Testy proxy korzystają z lokalnego adresu. Dopuszczamy jedno przekierowanie do wersjonowanej ścieżki edytora. Trasę zapisu sprawdzamy w pliku aktywnej witryny. Seahub rejestruje nawet OPTIONS jako błąd powiadomienia.

## v0.4.2 — Odzyskiwanie Seafile i OnlyOffice

Wersje odczytujemy z manifestu, przenośnego pliku seafile.env lub logów. Numery baz służą wyłącznie do sprawdzenia zgodności. Nazwy repozytoriów obrazów są stałe. Brakujący numer może podać administrator. Rozbieżność z wykrytą wersją blokuje zapis.

## v0.4.1 — Automatyczne rozpoznanie wersji Immich przy odzyskiwaniu

W czasie odzyskiwania odczytujemy najnowszy wpis public.version_history przez zapytanie tylko do odczytu. Zapisany numer w starym pliku może być nieaktualny. Wpisany numer lub kanał służy wyłącznie do porównania.

## v0.4.0 — Dysk systemowy i usuwanie aplikacji

Tryb system wymaga potwierdzenia UUID i stałej ścieżki /srv/server-manager-data. Wybór działa dla obu aplikacji, bez automatycznego kopiowania. Przy zmianie zerowane są lokalne wersje aplikacji, aby zachowany manifest na właściwym dysku określał odzyskiwaną wersję. Operacja remove_app usuwa tylko rozpoznane pliki oraz nieużywane obrazy aplikacji, bez czyszczenia wolumenów.

## v0.3.0 — Konfigurator i migracja Immich

Wersja PostgreSQL określa układ klastra, a wersję Immich ustala się oddzielnie. Panel może użyć danych wpisanych ręcznie, zapisanego manifestu lub opcjonalnego pliku. Zwykła aktualizacja zachowuje serię. Migracja v4 pozostawia bazę 14, zgodnie z [procedurą Immich](https://immich.app/blog/v4-migration). Zmiana bazy wymaga kolejnej kopii i potwierdzenia. Prywatny eksport działa na żądanie administratora poza historią zadań.

## v0.2.0 — Zasilanie i czas

Plan w /etc/server-manager/power.json jest oddzielony od importu konfiguracji. Timer systemd sprawdza aktualną minutę w strefie serwera, odnawia jednorazowy alarm rtc0 i przywraca ustawienie ethtool według MAC. Nie używa Persistent ani nadrabiania wyłączeń. Status i własny termin RTC zapisuje w /var/lib/server-manager/power-state.json.

## ADR-001: Python 3 (stdlib only) jako backend bez zewnętrznego demona HTTP
- **Status**: Przyjęta
- **Kontekst**: Wtyczka ma działać na świeżym Debianie 13 (x86_64) i nie wymagać budowania ani utrzymywania dodatkowego serwera API jako `root`.
- **Decyzja**: Modularny pakiet Python 3 w `plugin/backend/` wywoływany przez `cockpit.spawn` z `superuser: 'require'`, wykorzystujący wyłącznie bibliotekę standardową Pythona.
- **Uzasadnienie**: Zgodność z modelem bezpieczeństwa Cockpita, brak dodatkowej powierzchni ataku, brak zależności pip w produkcji, łatwe testowanie jednostkowe przez wstrzykiwanie mocka warstwy `CommandRunner`.

## ADR-002: Dedykowane jednostki systemd + `restart: "no"` w Docker Compose dla niezależności autostartu
- **Status**: Przyjęta
- **Kontekst**: Wymaganie 8.1 narzuca pełną niezależność autostartu od bieżącego stanu działania aplikacji (wszystkie 4 kombinacje również po restarcie serwera). Polityka Docker `unless-stopped` lub `always` powoduje, że po restarcie serwera demon `dockerd` uruchomi kontenery mimo wyłączonego autostartu w panelu.
- **Decyzja**: Każdy stos Docker zarządzany przez wtyczkę (`immich`, `seafile`) posiada własną jednostkę systemd (`server-manager-immich.service`, `server-manager-seafile.service`) z `RequiresMountsFor=/srv/archive` i `ExecStartPre=... verify-guard`. Kontenery w zarządzanych `compose.yaml` używają `restart: "no"`.
- **Konsekwencje**:
  - `systemctl start/stop` zmienia wyłącznie stan bieżący.
  - `systemctl enable/disable` zmienia wyłącznie autostart przy starcie systemu.
  - Po restarcie serwera uruchamiają się tylko te stosy, których jednostka systemd jest `enabled`, i tylko wtedy, gdy dysk `/srv/archive` o oczekiwanym UUID jest rzeczywiście zamontowany.

## ADR-003: Jednolity reverse proxy nginx dla Seafile + OnlyOffice (`/onlyoffice/` na porcie 8080)
- **Status**: Przyjęta
- **Kontekst**: Dostęp do Seafile i OnlyOffice musi działać zarówno w LAN, jak i zdalnie przez Tailscale HTTPS bez kupowania domeny, przekierowywania portów ani błędów mixed-content.
- **Decyzja**: Kontenery Seafile (`127.0.0.1:18080`) i OnlyOffice (`127.0.0.1:16233`) są wystawione przez nginx na wspólnym porcie `8080` (`/` dla Seafile, `/onlyoffice/` dla OnlyOffice) z pełną obsługą WebSocket i nagłówków proxy. Dla kompatybilności z istniejącymi instalacjami wykrywany i wspierany jest także osobny port `6233`. Tailscale Serve wystawia jeden punkt HTTPS (`https://<magicdns>:<port>` → `http://127.0.0.1:8080`), dzięki czemu edytor dokumentów działa pod tym samym originem HTTPS.
- **Konsekwencje**: Eliminacja mixed-content i konieczności konfigurowania dwóch osobnych tuneli HTTPS dla Seafile i OnlyOffice.

## ADR-004: Przenośna konfiguracja w `/srv/archive/.server-manager/`
- **Status**: Przyjęta
- **Kontekst**: Wymaganie 26.5 i 26.6 zakłada możliwość reinstalacji Debiana na dysku systemowym przy zachowaniu dysku danych `/srv/archive`.
- **Decyzja**: Po każdej instalacji, zmianie konfiguracji lub aktualizacji aplikacji backend zapisuje spójny manifest metadanych (wersje aplikacji, wersje silników baz danych PostgreSQL/MariaDB, pliki Compose, konfiguracje modułów i zabezpieczone sekrety `0600`) w `/srv/archive/.server-manager/` (`0700`).
- **Konsekwencje**: Po reinstalacji Debiana kreator odzyskiwania może automatycznie rozpoznać wersje baz danych i odtworzyć dokładnie kompatybilne obrazy Docker bez ryzyka niekompatybilnej migracji bazy.

## ADR-005: Przypinanie stabilnych wersji zamiast ślepego `latest`
- **Status**: Przyjęta
- **Kontekst**: Wymaganie 16 i 9 zabrania bezrefleksyjnego stosowania tagu `latest` oraz niezależnego aktualizowania sprzężonych komponentów (np. PostgreSQL/VectorChord w Immich, Seafile + MariaDB + OnlyOffice).
- **Decyzja**: Stosy przechowują jawne, kompatybilne wersje w `stacks/<app>/versions.json` oraz w `.env` i manifeście przenośnym. Aktualizator sprawdza najnowsze stabilne wydanie (np. GitHub Releases API dla Immich, katalog kompatybilności dla Seafile/OnlyOffice), weryfikuje wymagania migracji oraz miejsce na dysku i przed uruchomieniem pobiera obrazy ze sprawdzeniem fingerprintu Compose.

## ADR-006: Vanilla ES Modules + nowoczesny CSS (bez bundlera i bez CDN)
- **Status**: Przyjęta
- **Kontekst**: Wtyczka musi działać natywnie w Cockpit bez kroku budowania wymaganego na serwerze docelowym, bez zależności od internetu/CDN i w pełnej zgodności z CSP.
- **Decyzja**: Czysty HTML5 + CSS z tokenami zmiennych (`data-theme="light|dark"` + obsługa `prefers-color-scheme`) + moduły ES (`type="module"`) + natywne `<dialog>` dla okien modalnych i potwierdzeń.

## ADR-007: Asynchroniczny worker zadań oparty o `systemd-run` i `flock`
- **Status**: Przyjęta
- **Kontekst**: Instalacja Dockera, pobieranie obrazów Immich/Seafile czy strumieniowy backup mogą trwać kilkanaście minut i nie mogą zostać przerwane przez zamknięcie przeglądarki.
- **Decyzja**: Zastosowanie sprawdzonego z poprzedniej wersji `procesy` wzorca: `cli.py jobs submit` uruchamia `systemd-run --quiet --collect --unit=server-manager-job-<id>`, zapisuje postęp i logi w `/var/lib/server-manager/jobs/` i pilnuje wyłączności zasobów przez `flock` na grupach blokad (`storage`, `docker`, `immich`, `seafile`, `samba`, `tailscale`, `nginx`, `system`, `backup`, `apt`).

## Decyzje z 24 grudnia 2026

- Panel obsługuje jeden zatwierdzony dysk. Tworzy wyłącznie potrzebne katalogi aplikacji po sprawdzeniu UUID. Nie podmienia dysku na podstawie importowanego JSON.
- Świeży Immich korzysta z [wydania v4.0.1](https://github.com/immich-app/immich/releases/tag/v4.0.1) i układu zgodnego z [instrukcją Compose](https://docs.immich.app/install/docker-compose/). Zachowana starsza baza wymaga osobnego sprawdzenia.
- Seafile i OnlyOffice pozostają przy przypiętych obrazach. Konfiguracja powstaje po pierwszym uruchomieniu zgodnie z [instrukcją integracji](https://manual.seafile.com/13.0/extension/only_office/). Ścieżkę proxy przekazuje nagłówek opisany w [przykładzie ONLYOFFICE](https://github.com/ONLYOFFICE/document-server-proxy/blob/master/nginx/proxy-to-virtual-path.conf).
- nginx instaluje się na żądanie z APT. Oryginalną witrynę Lenovo rozpoznaje suma SHA-256. Panel zmienia tylko aktywne dowiązanie po potwierdzeniu i pozostawia pliki strony.
- Dodatkowy port SSH ma 180 sekund na próbę. Timer działa poza przeglądarką. Nie modyfikujemy zapory ani kluczy.

## Współistnienie wersji

Przy wykryciu starszego pakietu instalator rozróżnia nazwy. Samodzielne wdrożenie może przenieść starsze panele do kopii po weryfikacji. Przełączenie strony wymaga zgodności pliku i zgody administratora.

## Aktualizacja zewnętrznych aplikacji

Wewnętrzne zadania stosują prywatną kopię zweryfikowanego Compose. Wymagają zgodnego szablonu, aktywnego dysku, właściwych obrazów i spójnego stanu kontenerów. Aktualizują wyłącznie usługi aplikacyjne z --no-deps, bez czyszczenia zasobów. Obsługa nie zależy od innych wtyczek. Na czystym systemie instalacja pierwszej aplikacji pobiera zależności ze stabilnego repozytorium Docker.
