# Przekazanie prac z 26 grudnia 2026

## v0.4.4 — Machine Learning w Immich

Zmiany obejmują stacks/immich, backend/immich/ml.py, settings.py, migration.py, apps/cleanup.py, CLI, cockpit/modules/apps.js, testy i dokumentację. Serwer nasłuchuje na 2283, ML na 3003. Port hosta pozostaje konfigurowalny. Przeszły 103 testy Python, 7 Node, Bash, symulacje instalacji i test Chrome. Kontrola ML nie odczytuje prywatnych zdjęć. Pełny test wymaga wyszukania zdjęcia w zalogowanej sesji po indeksowaniu. Przy dalszych problemach sprawdź logi pobierania modeli i ustawienia adresów ML.

## v0.4.3 — Otwieranie i zapis dokumentów OnlyOffice

Zmieniono backend/seafile/manager.py, templates/nginx/seafile-onlyoffice.conf.example, testy konfiguracji, testy usług i dokumentację. Prefiks edytora pozostaje w X-Forwarded-Host. Powiadomienia o zapisie trafiają z pełną ścieżką do Seahub. Przeszło 99 testów Pythona, 7 Node, kontrola Bash, nginx -t i sprawdzenie trzech edytorów w Chrome. Na Debianie sprawdzono OPTIONS i odrzucenie pustego POST przez Seahub. Aktualizacja wtyczki zachowuje starsze witryny nginx. Po potwierdzeniu zapisu w logach pozostaje ponowne otwarcie kopii dokumentu na koncie testowym. Diagnostyka sprawdza regułę w pliku nginx, ponieważ Seahub loguje błąd dla OPTIONS.

## v0.4.2 — Odzyskiwanie Seafile i OnlyOffice

Dodano backend/seafile/recovery.py, cockpit/modules/seafile-recovery.js i tests/unit/test_seafile_recovery.py. Zmieniono CLI, menedżery aplikacji i Seafile, analizę dysku, formularze, szablon wersji, testy i instrukcje. Bez manifestu wykorzystujemy logi i potwierdzony numer obrazu. Przeszło 96 testów Python, 7 Node, kontrola Bash, Chrome i walidacja Compose. Na Debianie sprawdzono odczyt wersji. Nie uruchamiano rzeczywistych baz. Następny krok to test na izolowanej kopii z poprzednimi hasłami i kluczami JWT.

## v0.4.1 — Automatyczne rozpoznanie wersji Immich przy odzyskiwaniu

Zmieniono backend/immich/settings.py, backend/immich/manager.py, cockpit/modules/immich.js, testy kreatora, dysku, instalatora i przeglądarki oraz instrukcje. Wersję wybiera historia bazy. Przeszło 88 testów Python, 6 Node, kontrola Bash, testy Chrome z symulacją i Compose dla obu dysków. Nie sprawdzono pełnego startu z rzeczywistą biblioteką. Przy już istniejących kontenerach trzeba osobno zweryfikować konfigurację. Następny krok to próba odzyskania na izolowanej kopii.

## v0.4.0 — Dysk systemowy i usuwanie aplikacji

Dodano backend/apps/cleanup.py, cockpit/components/data-disk.js i tests/unit/test_system_data.py. Zmieniono CLI, kontrolę dysku, odinstalowanie, widoki aplikacji, instrukcje, testy i zapas miejsca na migrację Immich. Używany jest wspólny dysk i osobna operacja remove_app. PASS dla 85 testów Pythona, 6 Node, Bash, Chrome, obu konfiguracji Compose i 18 testów na Debianie z symulacją usług. Następny krok to instalacja i odtworzenie na izolowanej maszynie z próbnymi danymi. Nie przeprowadzano migracji działających aplikacji ani fizycznego kopiowania bibliotek.

## v0.3.0 — Konfigurator i migracja Immich

Wykonano formularz, import i prywatny ZIP, walidację połączenia przy odzyskiwaniu oraz plan migracji i dwa zadania. Dodano backend/immich/{settings,migration}.py, cockpit/modules/immich.js oraz tests/unit/test_immich_wizard.py. Zmieniono CLI, obsługę zadań, moduły aplikacji, dysku, kopii, formularze, style, testy i dokumentację. Decyzją projektową v4 pozostawia PostgreSQL 14 do osobnej operacji. PASS lokalnie dla 77 testów Pythona, 6 Node, Chrome z symulacją Cockpita, Compose i składni Bash. Nie uruchomiono silnika Docker ani usług Debiana. Następny krok to migracja na izolowanej kopii według README, w tym test przywracania po awarii. Nie instalowano tego wydania na serwerze.

## v0.2.0 — Zasilanie i czas

Wykonano panel Zasilanie i czas. Dodano backend/system/power.py, cockpit/modules/power.js, jednostki server-manager-power i tests/unit/test_power.py. Zmieniono CLI, menu, tłumaczenia, CSS, skrypty instalacyjne, testy i dokumentację. Decyzje i ograniczenia opisują DECISIONS oraz KNOWN_ISSUES. Przeszło 67 testów Python, 5 Node i test Chrome z symulacją. Kolejny krok to próba S5 z fizycznym dostępem i zgodą właściciela. Nie ustawiaj planu testowego na serwerze produkcyjnym.

## Wykonane prace

Karty Immich i Seafile oraz tabela aktualizacji używają wewnętrznych zadań. Dodano backend/apps/existing.py, tests/unit/test_existing_updates.py i templates/dashboard/alps.svg. Zmieniono CLI, moduły Docker, Immich, nginx i kopii zapasowych, frontend, portal oraz testy. Weryfikacja na Debianie rozpoznała oba projekty. Nie aktualizowano działających aplikacji ani baz. Następna próba obejmuje pobieranie pakietów na czystym Debianie i sprawdzanie odtwarzania na kopii danych.

Kontynuacja projektu Gemini na bazie `c027fb0` wraz z zastanymi zmianami w konfiguracji, obsłudze procesów, lokalizacjach i testach. Usunięto przyczyny zawieszania odczytów i powtórnego blokowania zadań. Dodano konsole z postępem, konfigurator instalacji, obsługę SSH, kontrolę dysku i nową stronę startową z instalacją nginx. Sprawdzono starszą stronę i wtyczki z katalogów sąsiednich bez zapisu w tych katalogach.

## Pliki nowe i zmienione

- Nowe moduły obejmują `backend/ssh/`, `backend/core/bundle.py`, `backend/nginx/registry.py`, `cockpit/modules/{installation,ssh}.js`, `cockpit/components/{forms,zip}.js`, `templates/dashboard/portal.css`, `templates/systemd/server-manager-links.*` i `scripts/package.py`.
- Zmiany obejmują `backend/cli.py`, rdzeń i moduły aplikacji, kontenerów, kopii, sieci, dysków i usług. Wykorzystano domyślne ścieżki z `backend/core/locations.py`. Zmieniono też widoki, style, stosy Compose, wzory nginx i systemd oraz skrypty cyklu życia.
- Testy obejmują `tests/unit/test_safety_workflows.py`, `tests/integration/`, dotychczasowe testy Python i JS oraz pomocnicze klasy symulujące system. Dokumentację zaktualizowano w katalogu głównym i `docs/RECOVERY.md`.
- Wynik skryptu pakowania trafia do `dist/server-manager.tar.gz`. Zrzuty strony w `dist/portal-*.png` są lokalnymi podglądami.

## Decyzje

Dysk danych pozostaje oddzielny i wymaga potwierdzonego UUID. Zmiana podstawowego dysku przy zainstalowanych aplikacjach wymaga migracji. Projekt nie przejmuje obcych kontenerów. Przełączenie poprzedniej strony wymaga potwierdzenia i zgodności pliku z oryginałem. Konfigurator eksportuje osobny zestaw sekretów dla nowej maszyny.

## Testy i wyniki

- PASS dla 53 testów Python, 5 testów Node, kontroli Bash i JS oraz testów lokalnych opisanych w TESTING.md.
- PASS dla eksportu 13 plików ZIP, dwóch symulowanych instalacji z prawdziwym Compose, testu składni nginx 1.28.0 i odpowiedzi serwera na 127.0.0.1.
- Przed poprawkami wykryto podwójną nazwę hosta nginx, chwilowo niski kontrast po zmianie motywu oraz błąd testu ścieżek macOS. Ponowne próby po poprawkach przeszły. Na Debianie wykryto odziedziczone etykiety Ubuntu w obrazach Seafile i OnlyOffice. Dodano test odczytu tagów i poprawiono moduł Docker.
- PASS dla SSH oraz odczytu HTTP z usług na Debianie 13.7. Sprawdzono integralność kopii poprzedniego panelu i strony. Wdrożono wtyczkę i portal na porcie 80. Po przypisaniu UUID w konfiguracji wtyczki diagnostyka przeszła 7/7 kontroli, a fstab i oba proxy pozostały bez zmian. Szczegóły serwera pozostają poza paczką.

## Pozostałe problemy i punkt startowy

Przeczytaj KNOWN_ISSUES.md. Rozpocznij od testu rozpakowanego pakietu na czystej maszynie Debian 13 z dwoma dyskami i konsolą awaryjną. Sprawdź najpierw instalację, świeże konta i edycję dokumentu. Następnie przetestuj aktualizacje w obu stanach działania, powrót po restarcie i odzyskanie z kopii. Porównaj aktywne witryny nginx, konfigurację Compose i UUID przed zmianą istniejącej maszyny. Zmiany na Lenovo wymagają zgody właściciela.
