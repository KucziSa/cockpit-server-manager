# Zadania po przeglądzie z 26 grudnia 2026

## v0.4.4 — Machine Learning w Immich

- [x] Oddzielne porty serwera i ML w szablonie, instalatorze i eksporcie.
- [x] Kontrola połączenia z serwera, naprawa ML i test wycofania po błędzie.
- [ ] Sprawdzenie wyszukiwania na koncie z zaindeksowaną biblioteką.

## v0.4.3 — Otwieranie i zapis dokumentów OnlyOffice

- [x] Usunięcie podwójnego prefiksu /onlyoffice i test przekierowania w przeglądarce.
- [x] Osobna trasa zapisu do Seahub i wykrywanie brakującej lub błędnej reguły proxy.
- [ ] Pełne sprawdzenie edycji i zapisu kopii dokumentu po zalogowaniu.

## v0.4.2 — Odzyskiwanie Seafile i OnlyOffice

- [x] Rozpoznawanie wersji Seafile i OnlyOffice oraz ręczne uzupełnianie braków.
- [ ] Sprawdzenie logowania, podglądu i edycji dokumentów na izolowanej kopii starego zestawu.

## v0.4.1 — Automatyczne rozpoznanie wersji Immich przy odzyskiwaniu

- [x] Wykrywanie wersji z historii Immich i blokowanie niezgodnego obrazu.
- [ ] Sprawdzenie pełnego odzyskiwania na izolowanej kopii.

## v0.4.0 — Dysk systemowy i usuwanie aplikacji

- [x] Jawny wybór dysku systemowego, ochrona brakującej partycji zewnętrznej i zmiana wyboru po odinstalowaniu.
- [x] Usuwanie aplikacji z zachowaniem danych i testy odzyskiwania.
- [ ] Na osobnym środowisku testowym potwierdzić cały cykl z działającymi kontenerami i odtwarzaniem kopii.

## v0.3.0 — Konfigurator i migracja Immich

- [x] Instalacja i odzyskiwanie bez ręcznego tworzenia Compose i .env, prywatny ZIP, formularz i kontrole migracji.
- [ ] Na izolowanym Debianie odtworzyć pełne dane testowe v3, przejść na v4 i osobno zmienić PostgreSQL. Potwierdzić autostart, wyszukiwanie i odtworzenie kopii.

## v0.2.0 — Zasilanie i czas

- [x] Harmonogram tygodniowy, obsługa RTC, Wake on LAN i instrukcja.
- [ ] Sprawdzić rzeczywiste wybudzenie z S5 i zachowanie po restarcie na maszynie z fizycznym dostępem.

## Wykonane lokalnie

- [x] Aktualizacja Immich, Seafile i OnlyOffice z własnymi dziennikami bez innych pakietów Cockpita. Automatyczna instalacja Docker i Compose. Nowy portal z pejzażem dziennym i nocnym.

- [x] Porównanie projektu Gemini ze starszymi wtyczkami i stroną Lenovo.
- [x] Poprawa komunikacji z Cockpitem, blokad, stanu zadań, dzienników i maskowania sekretów.
- [x] Interfejs instalacji, ZIP, prywatny pulpit serwera, pobieranie pakietu i generowanie plików.
- [x] Wybór zamontowanej partycji, ochrona UUID, progi zajętości i brakujące katalogi.
- [x] Rozdzielenie nowej instalacji od odzyskiwania. Kontrola wersji, portów i autostartu.
- [x] Podstawowy panel SSH z odwracalną próbą portu, IPv4 Tailscale i tryb uruchamiania.
- [x] Panel nginx, portal, tryby adresów, obsługa starej witryny i automatyczna synchronizacja portów.
- [x] Kontrole szablonów, testy przeglądarki, dokumentacja, pakowanie.

- [x] Instalacja obok starszej wtyczki, przełączenie portalu na porcie 80, kontrola dwóch proxy i diagnostyka dysku.
- [x] Widok wersji i logów zewnętrznych aplikacji Compose.

## Kolejne prace

- [ ] Debian 13 z osobnym dyskiem testowym. Wykonać checklistę TESTING.md i test odzyskania baz na kopii.
- [x] Sprawdzono stan serwera i uzyskano zgodę na wdrożenie panelu oraz przełączenie strony startowej.
- [ ] Zweryfikować Seafile, JWT, WebSocket i zapis dokumentu przez HTTPS Serve.
- [ ] Uzupełnić migracje między dyskami, wznawianie, wycofanie i niezależne lokalizacje z kontrolą każdej partycji.
- [ ] Rozszerzyć SSH o zarządzanie kluczami i użytkownikami, reguły sieciowe oraz diagnostykę zdalną.
- [ ] Rozszerzyć edytor portalu o własne grafiki, kolory i wykrywanie dodatkowych aplikacji.
- [ ] Sprawdzić zgodność funkcji ze starszymi wtyczkami na rzeczywistych usługach.
