# TESTING.md — Strategia testowania, wyniki i procedury

## v0.4.4 — Machine Learning w Immich

Przeszły 103 testy Pythona, 7 Node, kontrola Bash, Chrome z symulacją Cockpita oraz symulacje instalacji w obu trybach dysku z walidacją Docker Compose. Sprawdzono port hosta 2383, port serwera 2283, wewnętrzny port ML 3003, brak publikacji ML i zachowanie ustawień po migracji. Próby naprawy obejmują anulowanie, prawidłowe połączenie, błędny UUID, obcy projekt, zmieniony szablon i przywrócenie konfiguracji.

## v0.4.3 — Otwieranie i zapis dokumentów OnlyOffice

Przeszło 99 testów Pythona i 7 Node, kontrola Bash oraz symulacje instalacji w obu trybach dysku. Na Debianie z OnlyOffice 8.1.0.1 odtworzono HTTP 404 dla strony po przekierowaniu i powiadomienia o zapisie. Po zmianie przeszły nginx -t, próby trzech edytorów w Chrome i OPTIONS z kontenera OnlyOffice. Seahub odrzucił pusty POST bez podpisu zgodnie z oczekiwaniem (HTTP 200, error 1). Po zmianie w logach potwierdzono rzeczywisty zapis ze statusem 2 i pobranie pliku z HTTP 200 bez błędu aktualizacji. Diagnostyka sprawdza plik nginx bez wysyłania próbnego powiadomienia. Nie otwierano prywatnych dokumentów. Pełny test wymaga zapisania kopii, zamknięcia edytora i ponownego odczytu treści w Seafile.

## v0.4.2 — Odzyskiwanie Seafile i OnlyOffice

Przeszło 96 testów Python, 7 Node, kontrola Bash, Chrome z symulacją Cockpita oraz walidacja Compose dla obu trybów dysku. Sprawdzono rozpoznawanie wersji na Debianie bez uruchamiania usług. Testy obejmują brak jednej lub obu wersji, import .env, potwierdzenie, anulowanie, starszy wpis monitora i blokadę cofnięcia. Start rzeczywistych usług Seafile i OnlyOffice pozostaje do sprawdzenia.

## v0.4.1 — Automatyczne rozpoznanie wersji Immich przy odzyskiwaniu

Przeszło 88 testów Python, 6 Node, kontrola Bash, Chrome z symulacją Cockpita oraz walidacja Compose dla obu dysków. Potwierdzono wysłanie pustego pola, blokadę niezgodności oraz odczyt wersji zapytaniem na PostgreSQL 14. Nie przeprowadzano migracji produkcyjnej.

## v0.4.0 — Dysk systemowy i usuwanie aplikacji

Przeszło 85 testów Pythona i 6 Node, kontrola Bash, Chrome z symulacją Cockpita oraz walidacja Compose dla obu trybów. Uruchom `python3 -B tests/integration/installer.py` także z opcją `--system-disk`. W trybie symulowanym sprawdzono usunięcie, zmianę dysku, powrót do v3 i migrację v4 z bazą 14 oraz zachowanie dokumentów i kluczy Seafile. Na Debianie 13.8 zweryfikowano odczyt rzeczywistego systemu plików i 18 testów z symulowanymi usługami. Nie przeprowadzano migracji produkcyjnej.

## v0.3.0 — Konfigurator i migracja Immich

Lokalnie przeszło 77 testów Pythona, 6 Node, kontrola składni skryptów i Chrome z symulacją Cockpita (16 widoków, trzy szerokości, dwa motywy). Testy obejmują formularze, import, prywatny ZIP, potwierdzenia, zadania, zmianę dysku, błąd połączenia, niepełny zrzut i przejęcie starszego projektu. Skrypt `python3 -B tests/integration/installer.py` sprawdza odzyskanie bez plików i waliduje konfiguracje przez Docker Compose. Polecenia systemd, pobieranie obrazów, uruchomienie kontenerów i migracja klastra są symulowane. Na osobnym Debianie sprawdź oba etapy z README oraz odtwarzanie kopii przed wdrożeniem.

## v0.2.0 — Zasilanie i czas

67 testów Pythona i 5 testów Node. Testy power.py korzystają z plików tymczasowych i symulacji sterownika oraz systemctl. Chrome z symulacją Cockpita obejmuje 16 sekcji, formularz, anulowanie zmiany WoL i potwierdzenie harmonogramu. Test ręczny S5 i sprzętowego WoL pozostaje do wykonania zgodnie z README.

## Weryfikacja lokalna 24 grudnia 2026

Chrome sprawdza bezpośrednie zadania aktualizacji pojedynczej i zbiorczej, anulowanie, obsługę logów oraz blokadę nieznanego projektu. Dla obu wcześniejszych projektów sprawdzono na Debianie UUID, montowania i zgodność docker compose config przez verify-update. Pobieranie i odtwarzanie kontenerów oraz instalację APT testowano z symulowanym wykonawcą.

Z katalogu `plugin` uruchom poniższe polecenia. Testy przeglądarki wykorzystują Playwright i Chrome. Zmienne `PLAYWRIGHT_MODULE` oraz `CHROME_BINARY` pozwalają wskazać ich ścieżki. Testy konfiguracji wymagają CLI Docker Compose i nginx w PATH lub zmiennej `NGINX_BINARY`.

```bash
python3 -m unittest
node --test tests/unit/frontend.test.mjs
python3 tests/integration/installer.py
python3 tests/integration/configs.py
python3 tests/integration/nginx_http.py
node tests/integration/browser.mjs
node tests/integration/portal.mjs
python3 scripts/package.py
```

| Test | Wynik |
| --- | --- |
| Python | 53/53 PASS, w tym ochrona danych, SSH, aktualizacje i awarie proxy |
| Node | 5/5 PASS |
| Instalator i ZIP | PASS, 13 plików, oba zadania instalacji z symulacją systemu, prawdziwa walidacja Compose |
| Docker Compose | PASS, 4 usługi Immich i 6 Seafile z OnlyOffice, porty, ścieżki, hasła i JWT |
| nginx 1.28.0 | PASS, oba pliki w jednym nginx -t, osobny test HTTP na wolnym porcie 127.0.0.1 z inną witryną domyślną i nagłówkami Host IPv4 oraz IPv6 |
| Chrome i Cockpit | PASS, 15 sekcji, 3 szerokości, 2 motywy, CSP, formularze, obsługa błędu i podwójnego kliknięcia, tryb startu, przyciski aktualizacji, symulowane cockpit.spawn |
| Portal | PASS, 320, 390, 1024 i 1440 px, 3 motywy, trwałość ustawień, LAN, IP Tailscale, trasy HTTPS Serve i zmiana portu |
| Serwer | Debian 13.7, SSH i HTTP działają. Potwierdzono odpowiedź 200 z Immich, Seafile, OnlyOffice i Cockpita. Po instalacji potwierdzono widoczność pakietu w Cockpicie, zgodność sum archiwum, działanie timera, IPv4 Tailscale, SMART, UUID dysku i 7/7 kontroli diagnostycznych. Strona na porcie 80, CSS, JS i rejestr usług zwracają HTTP 200. Nie aktualizowano działających aplikacji |

W Debianie sprawdź także instalację nginx, zachowanie ręcznych konfiguracji, SSH przez usługę i gniazdo, próbę portu z drugiej sesji i automatyczny powrót po 180 sekundach. Sprawdź logi podczas pobierania obrazów i po powrocie do panelu. Porównaj stan autostartu i plików po nieudanej aktualizacji. Wyniki z poprzedniego przeglądu poniżej są historyczne.

## 1. Jak uruchomić testy lokalne (macOS / Linux)

```bash
cd plugin
# Kompilacja bajtkodu Pythona
python3 -m compileall -q backend

# Testy jednostkowe i bezpieczeństwa Pythona (stdlib unittest)
python3 -m unittest discover -s tests -p "test_*.py" -v

# Testy frontendu i walidacji CSP / i18n / dokumentacji (Node.js)
node --test tests/unit/frontend.test.mjs

# Sprawdzenie składni wszystkich modułów ES frontendu
for f in cockpit/components/*.js cockpit/modules/*.js; do node --check "$f"; done

# Walidacja składni skryptów powłoki
bash -n scripts/*.sh
```

## 2. Wyniki przeprowadzonych testów (2026-12-23, macOS — Python 3.14.7, Node v26.8.2)

| Zestaw testów | Polecenie | Wynik | Zakres |
| --- | --- | --- | --- |
| Kompilacja backendu | `python3 -m compileall -q backend` | **PASS** | Wszystkie moduły `.py` |
| Testy jednostkowe Storage & Recovery | `tests/unit/test_storage_and_recovery.py` | **8/8 PASS** | Wykrywanie dysku systemowego, nieznany FS, Mount Guard (brak montowania / zły UUID / exFAT), montaż po UUID z kopią fstab i bez `mkfs`, blokada niepustego katalogu, blokada odmontowania przy aktywnych kontenerach, blokada formatowania dysku systemowego, odzyskiwanie `PG_VERSION` + `mariadb_upgrade_info` + brak sekretów |
| Testy jednostkowe Aplikacje i Usługi | `tests/unit/test_apps_and_services.py` | **9/9 PASS** | Niezależność autostartu od start/stop, blokada startu bez Mount Guard, 3-trybowe odinstalowanie i blokada `purge_all`, diagnostyka Seafile↔OnlyOffice bez wycieku JWT, role Samba bez sudo + hasło na stdin + `testparm` rollback, Tailscale Serve konflikty/Funnel/stop bez wylogowania, nginx dashboard + `nginx -t` rollback, boot mode + power button drop-in + confirm reboot, backup export/import + SHA-256 |
| Testy bezpieczeństwa i walidacji | `tests/security/test_security_and_validation.py` | **6/6 PASS** | Command injection na wszystkich walidatorach, blokada `root`/`.server-manager`/portów/ścieżek `..`, odmowa zapisu przez symlinki, redakcja sekretów w logach, audyt AST backendu (brak `shell=True`/`eval`/`exec`/`os.system`/`0o777`), audyt CSP i manifestu Cockpita (brak inline JS, brak CDN, brak `innerHTML`) |
| Testy frontendu i dokumentacji (Node) | `tests/unit/frontend.test.mjs` | **5/5 PASS** | Wszystkie 11 sekcji nawigacji i tłumaczenia PL, wszystkie 9 stanów aplikacji, formatowanie bajtów/uptime, `manifest.json` (`Procesy` + CSP), obecność wszystkich 13 plików dokumentacji |
| Składnia JS ES Modules | `node --check cockpit/{components,modules}/*.js` | **PASS** | 18 plików `.js` |
| Składnia skryptów powłoki | `bash -n scripts/*.sh` | **PASS** | `install.sh`, `update.sh`, `uninstall.sh`, `doctor.sh` |
| Smoke-test CLI | `python3 backend/cli.py backup export-config` | **PASS** | Poprawna koperta JSON `{"ok": true, ...}` |

**Łącznie uruchomiono i zaliczono: 28 testów automatycznych (23 Python + 5 Node.js) + 3 kontrole statyczne/smoke — 0 niepowodzeń.**

## 3. Obowiązkowe testy integracyjne na docelowym Debianie 13 (NIEURUCHOMIONE na macOS)

Poniższe scenariusze **nie mogły zostać uruchomione** na hoście deweloperskim macOS (brak natywnego systemd, Cockpita, Dockera, urządzeń blokowych Linux, Samby, Tailscale i nginx). Należy je przeprowadzić na maszynie wirtualnej Debian 13 (z 2 wirtualnymi dyskami) lub fizycznym serwerze testowym:

1. **Świeża instalacja**: Debian 13 + Cockpit → `cd plugin && sudo bash scripts/install.sh` → `sudo bash scripts/doctor.sh`.
2. **Ponowna instalacja i aktualizacja**: `sudo bash scripts/install.sh` oraz `sudo bash scripts/update.sh` — weryfikacja zachowania istniejącej konfiguracji.
3. **Ochrona dysku danych (Mount Guard)**:
   - Odmontowanie `/srv/archive` → próba startu Immich i Seafile z UI oraz `systemctl start server-manager-immich.service` → musi zostać zablokowana.
   - Zmiana nazwy urządzenia (`/dev/sdb1` → `/dev/sdc1`) → montowanie po UUID działa bez utraty danych.
   - Podłączenie niewłaściwego dysku (inny UUID) → blokada uruchomienia aplikacji.
4. **Reinstalacja Debiana z zachowaniem dysku danych**: podłączenie dysku z `/srv/archive/{immich,seafile,.server-manager}` → kreator odzyskiwania montuje dysk bez formatowania, wykrywa wersje baz i odtwarza zgodne Compose.
5. **Niezależność autostartu (4 kombinacje + fizyczny reboot serwera)**:
   - `ON + Running → reboot → Running`
   - `ON + Stopped → reboot → Running`
   - `OFF + Running → reboot → Stopped`
   - `OFF + Stopped → reboot → Stopped`
6. **Immich**: pełna instalacja, kontrola zdrowia, logi, aktualizacja, odinstalowanie z zachowaniem danych.
7. **Seafile + OnlyOffice (LAN + Tailscale HTTPS)**: rzeczywiste otwarcie, edycja i zapis dokumentu `.docx`/`.xlsx` zarówno w sieci lokalnej, jak i przez Tailscale HTTPS Serve (weryfikacja braku mixed-content i poprawnego callbacku).
8. **Samba**: dodanie użytkowników z rolami (Admin udziałów, RW, RO), weryfikacja braku `sudo`, rzeczywiste logowanie i zapis/odczyt klienta SMB, blokowanie/odblokowanie, `testparm -s`, usunięcie dostępu Samba z zachowaniem konta Linux.
9. **Tailscale**: `tailscale up` (login), stop demona bez wylogowania, dodanie/edycja/usunięcie usług Serve, wykrycie konfliktu portów, zachowanie zewnętrznych reguł Serve.
10. **Strona startowa nginx**: edycja konfiguracji, sprawdzenie dynamicznych adresów w LAN i przez Tailscale HTTPS, `nginx -t` + rollback.
11. **Ustawienia systemowe**: przełączenie `graphical.target` ↔ `multi-user.target`, konfiguracja `HandlePowerKey=poweroff` w `/etc/systemd/logind.conf.d/`.
12. **Interfejs mobilny i desktopowy**: weryfikacja w przeglądarce (375px, 768px, 1440px), tryb jasny i ciemny, zero błędów CSP w DevTools.
