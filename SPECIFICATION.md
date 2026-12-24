# SPECIFICATION.md — Specyfikacja funkcjonalna wtyczki „Procesy” (`server-manager`)

Poniżej opisano zakres docelowy. Implementację i testy śledzą PROJECT_STATE.md oraz KNOWN_ISSUES.md.

## 1. Cel i zakres

Wtyczka Cockpit o nazwie wyświetlanej **„Procesy”** (katalog instalacyjny `/usr/share/cockpit/server-manager/`) przekształca świeży system **Debian 13 (x86_64)** (oraz nowsze wersje Debiana) w kompletny domowy serwer NAS, serwer multimediów i prywatną chmurę z zarządzaniem w pełni przez przeglądarkę.

Docelowy sprzęt referencyjny: serwer domowy klasy **Lenovo ThinkCentre M710q** z osobnym dyskiem systemowym oraz osobnym dyskiem na dane (`/srv/archive`).

---

## 2. Wymagania krytyczne (nadrzędne)

1. **Ochrona danych i reinstalacja systemu**:
   - System zakłada, że dysk systemowy z Debianem może zostać przeinstalowany, podczas gdy dysk danych zawiera istniejące biblioteki i bazy danych.
   - Bezwzględny zakaz automatycznego formatowania, tworzenia partycji, `wipefs`, zmiany UUID/etykiety lub nadpisywania baz danych.
   - Montowanie wyłącznie po UUID w `/etc/fstab` (z kopią zapasową przed każdą zmianą).
   - Blokada uruchomienia Immich oraz Seafile/OnlyOffice, gdy `/srv/archive` nie jest rzeczywistym punktem montowania oczekiwanego UUID (egzekwowana zarówno w backendzie, jak i w `ExecStartPre` + `RequiresMountsFor` w systemd).
   - Przenośna konfiguracja w `/srv/archive/.server-manager/` (uprawnienia `0700`, nigdy nieudostępniana przez nginx/Sambę) z kreatorami wykrywania i odzyskiwania istniejących instalacji.
2. **Niezależność autostartu od stanu działania**:
   - Cztery niezależne stany: `(autostart ON/OFF) × (uruchomiona/zatrzymana)`.
   - Start/Stop/Restart nigdy nie zmieniają autostartu; przełącznik autostartu nigdy nie uruchamia ani nie zatrzymuje aplikacji.
   - Dedykowane jednostki systemd (`server-manager-immich.service`, `server-manager-seafile.service`) + `restart: "no"` na kontenerach Compose.
3. **Zgodność z CSP Cockpita i brak zewnętrznych zależności**:
   - Ścisły nagłówek CSP, brak inline JS/CSS eventów, brak CDN, pełna responsywność (desktop, tablet, telefon), tryb jasny/ciemny/systemowy, interfejs po polsku z architekturą i18n.

---

## 3. Sekcje panelu (13 modułów)

1. **Przegląd serwera (`overview`)**: KPI CPU/RAM/dyski/temperatury/uptime, status dysku `/srv/archive`, skrót stanu aplikacji, szybkie przejścia i alerty krytyczne (np. odmontowany dysk danych lub wykryte niezaimportowane dane).
2. **Konfigurator pierwszego uruchomienia i odzyskiwania (`wizard`)**:
   - Tryb nowej instalacji (14 kroków z możliwością pominięcia kroków opcjonalnych i powrotu).
   - Tryb wykrywania i przejmowania istniejącej konfiguracji na działającym serwerze.
   - Tryb **Odzyskiwania po reinstalacji Debiana** (wykrycie dysku -> montaż RO -> analiza danych/wersji DB -> odtworzenie zgodnych wersji Compose -> weryfikacja -> uruchomienie).
3. **Dyski i pamięć masowa (`storage`)**:
   - Wykrywanie `lsblk`, `blkid`, `findmnt`, `smartctl`, `/etc/fstab`, LUKS/LVM/RAID, duplikatów UUID, niepustych katalogów pod punktem montowania.
   - Niedestrukcyjny montaż istniejących partycji (z zachowaniem etykiety), bezpieczne odmontowanie (blokada, gdy kontenery używają dysku), opcjonalny osobny tryb przygotowania nowego dysku (wieloetapowe potwierdzenie + blokada dysku systemowego).
4. **Aplikacje (`apps`)**:
   - Wspólna karta aplikacji (wersja, dostępna wersja, stan instalacji/działania/zdrowia, autostart, porty, lokalizacja danych, CPU/RAM, adresy, ostatnia aktualizacja, przyciski kontekstowe, odinstalowanie w 3 trybach).
   - **Immich** (domyślny port `2283`, `/srv/archive/immich/{library,postgres}`, opcjonalna akceleracja sprzętowa VAAPI/QuickSync `/dev/dri`, bezpieczne aktualizacje z kontrolą kompatybilności).
   - **Seafile + OnlyOffice** (domyślny port `8080`, `/srv/archive/seafile/{data,mysql,onlyoffice}`, wspólny stos + status per komponent, gotowa integracja JWT, reverse proxy nginx, obsługa LAN oraz Tailscale HTTPS bez mixed-content, pełna diagnostyka integracji).
5. **Kontenery Docker (`docker`)**:
   - Instalacja Docker CE + Compose v2 z oficjalnego repozytorium Debiana.
   - Grupowanie kontenerów według aplikacji (Immich, Seafile, inne/zewnętrzne), metryki CPU/RAM, zdrowie, porty, sieci, wolumeny, obrazy, logi, szczegóły, start/stop/restart. Ochrona zewnętrznych kontenerów.
6. **Samba i użytkownicy (`samba`)**:
   - Natywna usługa `smbd.service` (instalacja, start/stop/restart, autostart, logi, aktualizacja, odinstalowanie).
   - Zarządzanie użytkownikami (tabela: nazwa, status, rola, grupy, udziały, uprawnienia RO/RW; role: administrator udziałów, RW, RO, niestandardowy — realnie odwzorowane w grupach systemowych i `smb.conf`, bez `sudo`).
   - Zarządzanie udziałami (domyślny katalog wykrywany przez XDG `/home/<user>/{Pulpit,Desktop}/samba`, widoczność, włącz/wyłącz, adresy `smb://`, walidacja `testparm`, ochrona niezarządzanych udziałów, zakaz `chmod 777`).
7. **Tailscale (`tailscale`)**:
   - Instalacja, aktualizacja, odinstalowanie, logowanie (URL auth) / wylogowanie, start/stop/restart, autostart (stop nie wylogowuje!).
   - Rozróżnienie stanu demona `tailscaled` od stanu zalogowania/połączenia.
   - IPv4, IPv6, hostname, MagicDNS, lista peerów, logi, diagnostyka.
   - Sekcja **Usługi** (Tailscale Serve: HTTP/HTTPS/TCP, porty, lokalny host/port, opcjonalna ścieżka, konflikty portów, ochrona obcych reguł, osobny wyłączony domyślnie Funnel z ostrzeżeniem).
8. **Strona startowa nginx (`dashboard`)**:
   - Domyślny port `80`, 3 kafelki domyślne (Seafile `:8080`, Immich `:2283`, Cockpit `:9090`), responsywny, lekki, tryb jasny/ciemny.
   - Konfigurator: włącz/wyłącz, nazwa serwera, tytuł, opis, logo, motyw, kolejność/nazwy/ikony/ukrywanie/dodawanie/usuwanie przycisków, osobne adresy lokalne i zdalne (LAN IP, `.local`, Tailscale IP, MagicDNS, HTTPS Serve), podgląd na żywo, `nginx -t` przed przeładowaniem, ochrona innych witryn nginx.
9. **Ustawienia systemowe (`system`)**:
   - Tryb uruchamiania (`graphical.target` / `multi-user.target`): stan bieżący, domyślny, obecność GUI, jednorazowe włączenie/wyłączenie GUI vs trwała zmiana, bez wyłączania usług serwerowych.
   - Przycisk zasilania (`/etc/systemd/logind.conf.d/90-server-manager-power.conf`, domyślnie `HandlePowerKey=poweroff`, wykrywanie konfliktów z DE).
   - Informacje systemowe, uptime, temperatury, CPU/RAM/dyski, sieć, hostname, restart i wyłączenie z potwierdzeniem.
10. **Aktualizacje i kopie zapasowe (`updates`)**:
    - Jednoprzyciskowa aktualizacja aplikacji (12-etapowy bezpieczny pipeline z weryfikacją miejsca, wersji, migracji, kopii konfiguracji, zachowaniem autostartu i zakazem ślepego `latest`).
    - Opcja „Aktualizuj wszystkie aplikacje” w bezpiecznej kolejności.
    - Eksport/import konfiguracji, kopie konfiguracji/baz danych, strumieniowe backupy przystosowane do zbiorów >100 GB (bez ładowania w RAM i bez przesyłania przez przeglądarkę).
11. **Diagnostyka i logi (`diagnostics`)**:
    - Kompleksowy test zdrowia systemu (`doctor`), diagnostyka dysku danych, Docker, integracji Seafile↔OnlyOffice (DNS, kontenery, HTTPS, callback, JWT bez ujawniania sekretu), Tailscale, Samby (`testparm`), nginx (`nginx -t`), dziennik zadań długotrwałych i logi usług.

12. **Instalacja** obejmuje instrukcję odtworzenia serwera, eksport plików, zapis na pulpicie Linux i pobranie pakietu.
13. **SSH** obejmuje wykrycie pakietu, stan usługi i gniazda, sesje, logi, instalację i aktualizację oraz dodawanie portu z wycofaniem. Dalszy zakres opisano w TASKS.md.
