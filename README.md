# Procesy dla Cockpita na Debianie 13

Wersja do prób na oddzielnej maszynie. Stan testów znajdziesz w [TESTING.md](TESTING.md), a ograniczenia w [KNOWN_ISSUES.md](KNOWN_ISSUES.md).

## Pobranie i zgodność

Pobierz `server-manager.tar.gz` oraz `server-manager.tar.gz.sha256` z wydania, jeśli są dostępne. W katalogu z plikami uruchom `sha256sum -c server-manager.tar.gz.sha256`. Aby zbudować paczkę z kodu źródłowego, wykonaj `python3 scripts/package.py` w katalogu zawierającym ten plik README. Archiwum powstanie w `dist/`.

Potrzebujesz jednej wtyczki **Procesy**. Instalator pobierze brakujące składniki Cockpita oraz narzędzia systemowe. Przy pierwszej instalacji Immich lub Seafile na czystym Debianie panel sam skonfiguruje [stabilne repozytorium Dockera](https://docs.docker.com/engine/install/debian/) i pobierze przez APT Docker Engine i docker-compose-plugin. Potrzebny jest dostęp do internetu. Istniejący sprawny silnik i działające polecenie docker compose pozostają bez zmian.

## Pierwsze uruchomienie

Przenieś `server-manager.tar.gz` na maszynę testową i rozpakuj w pustym katalogu.

```bash
tar -xzf server-manager.tar.gz
cd plugin
sudo bash scripts/install.sh
```

1. Włącz dostęp administracyjny w Cockpicie pod adresem `https://<serwer>:9090/server-manager`. Wybierz **Instalacja**. Tam znajdziesz instrukcję, kopię pakietu oraz opcjonalny generator osobnego zestawu Compose i .env.
2. W **Dyskach** sprawdź UUID i montowanie osobnego dysku. Przy istniejących bibliotekach skorzystaj z [procedury odzyskania](docs/RECOVERY.md). Podczas nowej instalacji panel utworzy brakujące katalogi aplikacji w wybranym punkcie montowania.
3. W **Stronie startowej nginx** kliknij **Zainstaluj nginx i stronę** lub **Zainstaluj stronę startową**. Domyślnie strona odpowiada przez HTTP na porcie 80. W przypadku istniejącej witryny porównaj konfiguracje. Nigdy nie usuwaj działającego proxy, aby zwolnić port.
4. W **Immich** lub **Seafile** kliknij **Zainstaluj**. W oknie aplikacji skonfiguruj porty, autostart i administratora Seafile. Konto Immich załóż podczas pierwszego otwarcia w zaufanej sieci. OnlyOffice korzysta ze wspólnego JWT z Seafile. Do testów użyj osobnych, pustych katalogów.
5. Sprawdź **Tailscale**, **SSH** i **Sambę**. W **Ustawieniach systemowych** znajdziesz tryb uruchamiania. Motywy strony i panelu możesz zmienić niezależnie.
6. Zlecenia instalacji i aktualizacji mają własne konsole. Historię odczytasz w **Diagnostyce**. Wykonaj kopię na oddzielnym dysku i sprawdź jej odtworzenie przed aktualizacją.

**Uwaga** Pobierany ZIP zawiera jawne hasła. Każde generowanie tworzy nowe sekrety. Zachowaj osobną prywatną kopię rzeczywistych plików .env.

## Aktualizacja, diagnostyka i odinstalowanie wtyczki

W menu po lewej wybierz **Immich** lub **Seafile**. Karta pokazuje stan, wersję, kontenery i ich logi. W przypadku instalacji zarządzanej przez tę wtyczkę wybierz **Aktualizuj** i sprawdź komunikat przed potwierdzeniem.

W przypadku wcześniejszych, rozpoznanych projektów z pulpitu użyj **Aktualizuj Immich** albo **Aktualizuj Seafile**. Potwierdź przez **Pobierz i aktualizuj**. Postęp widać w konsoli zadania. Używany jest dotychczasowy kanał obrazu, np. v3 albo 13.0-latest. Tagi przypięte do konkretnej wersji, w tym OnlyOffice 8.1.0.1, pozostają przypięte. Panel sprawdza UUID, katalogi, wersje i zgodność usług oraz zapisuje prywatną kopię plików Compose i .env. Bazy i ich obrazy pozostają bez zmian. Zatrzymany projekt zostaje zatrzymany.

Przed aktualizacją zabezpiecz osobno biblioteki i bazy. Polecenia kontrolne na serwerze to `sudo python3 /usr/local/lib/server-manager/backend/cli.py immich verify-update` i analogicznie `seafile verify-update`. Sprawdzają wcześniejsze projekty bez pobierania obrazów. Dla nowych instalacji panel korzysta z dołączonych szablonów, a dla Immich sprawdza najnowsze wydanie w tej samej linii poprawek. Zmiana głównej wersji wymaga planu migracji.

```bash
# Aktualizacja samej wtyczki (nie zmienia konfiguracji ani nie aktualizuje aplikacji)
sudo bash scripts/update.sh

# Diagnostyka stanu systemu i wtyczki
sudo bash scripts/doctor.sh

# Odinstalowanie wtyczki (domyślnie zachowuje wszystkie aplikacje i dane!)
sudo bash scripts/uninstall.sh
```

## Dokumentacja projektu

- [AGENTS.md](./AGENTS.md) — zasady pracy dla agentów AI
- [SPECIFICATION.md](./SPECIFICATION.md) — pełna specyfikacja funkcjonalna
- [ARCHITECTURE.md](./ARCHITECTURE.md) — architektura i sieć Seafile/OnlyOffice/Tailscale
- [SECURITY.md](./SECURITY.md) — model bezpieczeństwa i ochrony danych
- [DECISIONS.md](./DECISIONS.md) — decyzje architektoniczne (ADR)
- [TESTING.md](./TESTING.md) — testy jednostkowe, bezpieczeństwa i integracyjne
- [PROJECT_STATE.md](./PROJECT_STATE.md) / [TASKS.md](./TASKS.md) / [HANDOFF.md](./HANDOFF.md) — bieżący stan projektu
