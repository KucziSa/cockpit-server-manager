# AGENTS.md — Główne instrukcje dla agentów AI

Ten plik jest **nadrzędnym źródłem zasad pracy** dla wszystkich agentów AI (Google Gemini, OpenAI Codex oraz innych) rozwijających wtyczkę Cockpit **„Procesy”** (`server-manager`) w katalogu `plugin/`.

Pozostałe pliki dokumentacji nie mogą być sprzeczne z niniejszym dokumentem.

---

## 1. Zasady bezwzględne

1. **Tylko katalog `plugin/`**: Cały kod źródłowy, szablony, skrypty, testy i dokumentacja powstają wyłącznie wewnątrz katalogu `plugin/`. Nie modyfikuj starszych katalogów referencyjnych (`../cockpit-wtyczki`, `../pliki-docker`, `../strona-internetowa`, `../scripts`, `../tests`) bez wyraźnej zgody użytkownika.
2. **Brak zaufania do pamięci poprzednich sesji**: Jedynym źródłem prawdy o stanie projektu są pliki w `plugin/`, historia Git oraz wyniki faktycznie uruchomionych testów.
3. **Ochrona danych użytkownika jest nadrzędna**:
   - Nigdy nie formatuj dysku automatycznie (`mkfs`, `wipefs`, `dd`, `parted`, `sgdisk` wyłącznie w jawnym, wieloetapowo potwierdzonym trybie przygotowania dysku).
   - Nigdy nie pozwalaj aplikacjom (Immich, Seafile/OnlyOffice) uruchamiać się ani zapisywać danych do niezamontowanego katalogu `/srv/archive` na dysku systemowym.
   - Zawsze weryfikuj rzeczywisty punkt montowania oraz UUID dysku danych przed startem, instalacją, aktualizacją i odzyskiwaniem.
   - W razie niepewności zatrzymaj operację i poinformuj użytkownika.
4. **Niezależność autostartu od stanu działania**:
   - `start` / `stop` / `restart` nie zmieniają autostartu.
   - Zmiana autostartu (`enable` / `disable`) nie uruchamia ani nie zatrzymuje działającej aplikacji.
   - Kontenery zarządzane przez dedykowane jednostki systemd muszą mieć `restart: "no"` w Docker Compose, aby demon Docker nie uruchamiał ich samoczynnie po restarcie przy wyłączonym autostarcie.
5. **Bezpieczeństwo kodu i Cockpit CSP**:
   - Zero `inline onclick`, zero `eval`, zero `new Function`, zero zewnętrznych CDN.
   - Zero przekazywania niesprawdzonych danych do powłoki (`shell=True` zakazane). Zawsze listy argumentów (`subprocess.run([...])`).
   - Hasła i sekrety wyłącznie na `stdin` (JSON) lub w plikach `0600` poza katalogiem kodu źródłowego (np. `/etc/server-manager/`, `/srv/archive/.server-manager/`). Nigdy w `argv`, `localStorage`, logach zadań ani Git.
   - Nie stosuj `chmod 777` ani automatycznego `docker system prune`.
   - Nie dodawaj zwykłych użytkowników do grupy `docker`.
6. **Uczciwość raportowania**:
   - Nie oznaczaj funkcji jako ukończonej, jeśli istnieje tylko UI bez działającego backendu.
   - Nie raportuj testów, których faktycznie nie uruchomiono. Wyraźnie rozróżniaj testy jednostkowe/statyczne od testów integracyjnych na docelowym Debianie 13.

---

## 2. Procedura rozpoczęcia każdej sesji

1. Sprawdź `pwd` i strukturę `plugin/`.
2. Przeczytaj `AGENTS.md`, `PROJECT_STATE.md`, `TASKS.md`, `HANDOFF.md`, `DECISIONS.md` i `KNOWN_ISSUES.md`.
3. Sprawdź `git status` i `git log -n 10 --oneline` (jeśli w `plugin/` zainicjalizowano repozytorium Git).
4. Zweryfikuj aktualny stan kodu i nie nadpisuj działających rozwiązań bez uzasadnienia.
5. Kontynuuj od bieżącego etapu wskazanego w `HANDOFF.md` i `TASKS.md`.

---

## 3. Procedura zakończenia każdej sesji

1. Uruchom dostępne testy (`python3 -m unittest`, testy Node, walidację składni `bash -n`, sprawdzenie CSP i bezpieczeństwa).
2. Zaktualizuj obowiązkowo:
   - `PROJECT_STATE.md`
   - `TASKS.md`
   - `CHANGELOG.md`
   - `TESTING.md`
   - `HANDOFF.md`
   - `DECISIONS.md` / `KNOWN_ISSUES.md` (jeśli pojawiły się nowe decyzje lub ograniczenia)
3. W `HANDOFF.md` zawrzyj wszystkie wymagane sekcje: wykonane zadania, utworzone/zmodyfikowane pliki, decyzje, uruchomione testy (PASS/FAIL/nieprzetestowane), pozostałe problemy oraz punkt startowy dla kolejnego agenta.

---

## 4. Struktura katalogu `plugin/`

- `cockpit/` – frontend wtyczki Cockpit (`manifest.json`, `index.html`, `styles/`, `components/`, `modules/`, `assets/`).
- `backend/` – modularny backend Python 3 uruchamiany przez `cockpit.spawn` z kontrolowanym podnoszeniem uprawnień (`superuser: "require"`).
- `stacks/` – zarządzane przez projekt pliki `compose.yaml` i `env.example` dla Immich oraz Seafile+OnlyOffice.
- `templates/` – szablony nginx, Samba, systemd oraz strony startowej dashboardu.
- `scripts/` – `install.sh`, `update.sh`, `uninstall.sh`, `doctor.sh`.
- `tests/` – testy jednostkowe Python i JS, testy bezpieczeństwa i instrukcje testów integracyjnych.
- `docs/` – dodatkowa dokumentacja operacyjna i odtwarzania awaryjnego.

---

## 5. Konwencje techniczne

- **Backend**: Python 3.11+ (docelowo Debian 13, standardowa biblioteka — zero zewnętrznych zależności pip w produkcji).
- **Frontend**: Vanilla ES Modules + nowoczesny CSS z tokenami jasny/ciemny zgodnymi z Cockpit, 100% zgodność z CSP, zero frameworków zewnętrznych i zero CDN.
- **Komunikacja**: JSON na `stdout` (format ustandaryzowany `{ "ok": true, "data": ..., "meta": ... }` lub błędy z kodem wyjścia != 0 i strukturą błędu JSON), wejście z wrażliwymi danymi na `stdin`.
- **Zadania długotrwałe**: `systemd-run` + `flock` + pliki stanu/logów w `/var/lib/server-manager/jobs/` (`0700`).
- **Polityka przeglądarek**: Nowoczesne przeglądarki desktop i mobile (Baseline Widely Available; elementy jak `<dialog>` używane natywnie bez zewnętrznych bibliotek).

## 6. Zadania związane z SSH i portalem

Przy zmianach SSH zachowaj dostęp przez dotychczasowe porty, sprawdzenie sshd i niezależne wycofanie próby. Przed zmianami na rzeczywistym serwerze uzyskaj zgodę właściciela. Zweryfikuj nginx i HTTP osobno. Nie publikuj plików .env ani eksportu ZIP w katalogu strony.
