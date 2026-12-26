# CHANGELOG.md — Historia zmian

## v0.4.4 — Machine Learning w Immich

Naprawiono dziedziczenie portu 2283 przez Machine Learning, które mogło powodować HTTP 500 w wyszukiwaniu inteligentnym. Dodano sprawdzanie połączenia z kontenera Immich i naprawę zarządzanej konfiguracji z kopią zapasową. Zachowano rozpoznawanie starego szablonu podczas migracji i usuwania aplikacji.

## v0.4.3 — Otwieranie i zapis dokumentów OnlyOffice

Poprawiono generator i szablon nginx. Usunięto podwójny prefiks powodujący „Cannot GET” i błąd HTTP 404 przy zgłaszaniu zapisu do Seafile. Diagnostyka sprawdza stronę edytora po przekierowaniu i trasę powiadomień o zapisie.

## v0.4.2 — Odzyskiwanie Seafile i OnlyOffice

Dodano automatyczny odczyt wersji, opcjonalne pola w formularzu i import starego pliku .env. Odzyskiwanie przypina poprzednie obrazy i sprawdza ich wersje ponownie przed zapisem. Nowe instalacje i aktualizacje używają Seafile 13.0.32. OnlyOffice 8.1.0.1 można odzyskać i później oddzielnie uruchomić aktualizację zestawu.

## v0.4.1 — Automatyczne rozpoznanie wersji Immich przy odzyskiwaniu

Odzyskiwanie Immich przypina wydanie z bazy. Pole wersji można zostawić puste. Rozbieżność zatrzymuje start przed instalacją jednostki systemd.

## v0.4.0 — Dysk systemowy i usuwanie aplikacji

Dodano wybór dysku systemowego, zapamiętanie poprzedniej ścieżki i UUID, potwierdzanie zmiany dysku oraz przycisk Usuń tylko aplikację dla Immich i Seafile z OnlyOffice. Dodano testy powrotu do v3, przejścia na v4 i odzyskania Seafile.

## v0.3.0 — Konfigurator i migracja Immich

Dodano formularz instalacji i odzyskiwania Immich z opcjonalnym wczytaniem .env, prywatny eksport konfiguracji Immich i Seafile oraz wskazówki o kopiach. Aktualizacja Immich pozostaje w jednej serii. Panel obsługuje jawnie potwierdzane przejście v3 → v4, osobną zmianę PostgreSQL 14 → 19, kontrolę dysku, zrzut SQL i postęp w konsoli.

## v0.2.0 — Zasilanie i czas

Dodano zakładkę Zasilanie i czas z tygodniowym planem startu i wyłączenia, ochroną alarmu RTC, przełącznikiem Wake on LAN i instrukcją dla drugiego urządzenia.

## 24 grudnia 2026

- Zastąpiono przejścia do wcześniejszych wtyczek wbudowaną aktualizacją Compose. Instalacja aplikacji pobiera brakujący silnik Docker i Compose. Dodano portal z ilustracją gór, zegarem i listą usług.

- Wtyczka rozpoznaje dwa sprawdzone warianty starszej strony. Instalator rozróżnia starą i nową pozycję w menu i normalizuje daty w archiwum.

- Dodano podgląd wersji i logów zewnętrznych aplikacji Compose. Seafile i OnlyOffice pokazują tag obrazu bez odziedziczonych etykiet systemu bazowego. Podsumowanie serwera pobiera statystyki Docker raz dla obu aplikacji.
- Dodano instalator z eksportem plików i paczki, moduł SSH oraz dzienniki aktualizowane w czasie pracy.
- Poprawiono transport Cockpita, blokady, kontrolę dysku, ochronę istniejących danych, aktualizacje, kopie SQL i odczyt adresu Tailscale.
- Uaktualniono szablon nowej instalacji Immich, ustawienia Seafile i OnlyOffice oraz kontrolę zgodności odzyskiwania.
- Dodano portal, opcjonalną instalację nginx, synchronizację adresów oraz kontrolę odpowiedzi HTTP i przywracanie plików.
- Dodano testy instalatora, ZIP, Chrome, Docker Compose i lokalnego nginx. Stan wdrożenia opisuje HANDOFF.md.

Format oparty o [Keep a Changelog](https://keepachangelog.com/pl/1.1.0/).

## [1.0.0-rc1] - 2026-12-23

### Dodane
- **Etap 0**: Audyt materiałów referencyjnych, utworzenie struktury `plugin/` oraz kompletu 13 plików dokumentacji.
- **Etap 1**: Rdzeń backendu (`backend/core/`: `errors.py`, `validation.py`, `runner.py`, `files.py`, `config.py`, `locks.py`, `jobs.py`, `wizard.py`), zunifikowany CLI `backend/cli.py`, manifest Cockpita (`Procesy`, ścisły CSP), responsywny szkielet UI i komponenty (`i18n.js`, `dom.js`, `api.js`, `modal.js`, `toast.js`, `theme.js`).
- **Etap 2**: Moduł `backend/storage/` (`detector.py`, `guard.py`, `manager.py`, `recovery.py`) z twardą ochroną Mount Guard, zakazem automatycznego formatowania, detekcją wersji PostgreSQL/MariaDB i odzyskiwaniem po reinstalacji Debiana; moduł `backend/docker/` i wspólny `backend/apps/` z niezależnym autostartem przez dedykowane jednostki systemd.
- **Etap 3**: Stos `stacks/immich/` (`compose.yaml`, `compose.hwaccel.yaml`, `env.example`, `versions.json`) oraz `backend/immich/manager.py` (instalacja, odzyskiwanie, VAAPI/QuickSync, bezpieczne aktualizacje, 3-trybowe odinstalowanie).
- **Etap 4**: Stos `stacks/seafile/` (`compose.yaml`, `env.example`, `versions.json`) oraz `backend/seafile/manager.py` (jednolity reverse proxy nginx `/` + `/onlyoffice/`, integracja JWT w `seahub_settings.py`, 7-punktowa diagnostyka bez ujawniania sekretów).
- **Etap 5**: Moduł `backend/tailscale/manager.py` (rozróżnienie demona i połączenia, stop bez wylogowania, pełny menedżer usług Tailscale Serve z ochroną zewnętrznych reguł i bramką dla Funnel).
- **Etap 6**: Moduł `backend/samba/manager.py` (natywne `smbd`, wykrywanie XDG Pulpit/Desktop, realne role `smb-admins`/`smb-rw`/`smb-ro`/`smb-users` bez `sudo`, hasła przez `stdin`, walidacja `testparm` z rollbackiem).
- **Etap 7**: Moduł `backend/nginx/manager.py` (strona startowa z dynamicznymi adresami LAN vs Tailscale HTTPS i `nginx -t` + rollback) oraz `backend/system/manager.py` (tryb GUI/CLI trwały i jednorazowy, przycisk zasilania przez `/etc/systemd/logind.conf.d/`, metryki i potwierdzany restart/poweroff).
- **Etap 8**: Moduł `backend/backup/manager.py` (eksport/import konfiguracji, strumieniowe kopie z SHA-256 przystosowane do >100 GB, aktualizacja zbiorcza) oraz skrypty `scripts/{install,update,uninstall,doctor}.sh`.
- **Etap 9**: Komplet 11 modułów UI w `cockpit/modules/` oraz pakiet testów (`tests/unit/`, `tests/security/`).

### Naprawione (podczas weryfikacji testowej)
- `backend/storage/manager.py`: `_active_containers_using_path` porównuje zarówno surowe, jak i kanonizowane (rozwiązane po symlinkach) ścieżki punktu montowania.
- `backend/core/files.py`: zastąpiono maskę bitową `0o777` standardowym `stat.S_IMODE(existing.st_mode)`.
