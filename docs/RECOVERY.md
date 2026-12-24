# Odzyskiwanie po reinstalacji Debiana

1. Zachowaj oddzielną kopię bibliotek, zrzutów SQL, plików środowiska i katalogu `.server-manager`. Zweryfikuj możliwość odczytu kopii. Reinstaluj wyłącznie dysk systemowy.
2. Rozpakuj pakiet, przejdź do katalogu `plugin` i wykonaj `sudo bash scripts/install.sh`. Zaloguj się do Cockpita przez HTTPS na porcie 9090 z dostępem administracyjnym.
3. W sekcji **Dyski i pamięć masowa** porównaj model, rozmiar i UUID z poprzednią konfiguracją. Wybierz **Skanuj dane (RO)**. Przy nieznanym systemie plików lub brakach danych przerwij operację. Nie używaj formatowania.
4. Wybierz **Zamontuj bez formatowania** lub **Wybierz jako dysk danych**. Potwierdź punkt montowania i zapis przy starcie. Sprawdź, czy panel potwierdza prawidłowy UUID. Zachowaj oryginalny manifest przed zmianami w panelu.
5. Otwórz **Konfigurator i odzyskiwanie**. Przywrócenie metadanych nie zakłada użytkowników Samby ani nie loguje do Tailscale. Zweryfikuj te usługi osobno.
6. Zainstaluj Docker z Compose. Dla Seafile przygotuj nginx przez **Strona startowa nginx**. Porównaj aktywne witryny, porty i domeny. Nie przejmuj obcych projektów Compose.
7. W **Aplikacjach** użyj **Odzyskaj istniejącą instalację**. Użyj zapisanych haseł i JWT. Eksport nowej instalacji generuje inne sekrety. Sprawdź wersje w manifeście, PG_VERSION oraz wersję MariaDB. Gdy brakuje zgodnej wersji, wykonaj plan migracji na kopii.
8. Sprawdź logowanie, miniatury, oryginały zdjęć, pobieranie plików, zapis dokumentu oraz dostęp LAN i Tailscale. Dopiero po weryfikacji kopii i działania usług rozważ aktualizację.
