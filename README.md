# Parlameter Komen

Občinska različica [Parlametra](https://github.com/danesjenovdan/parlameter),
po vzoru [veje za Medvode](https://github.com/danesjenovdan/parlameter/tree/medvode).
`parlasite` uporablja `sl-obcina-komen` za besedila in poti, `parlacards` pa pod
isto oznako gradi prevode kartic. Seje, glasovanja in svetnike bere iz Parladata,
ne neposredno z občinskega spletišča.

## Lokalni zagon z Docker Compose

1. Pripravi ločeno razvojno bazo za Komen. Compose uporablja omrežje gostitelja,
   zato pred zagonom ustavi morebitno drugo lokalno instanco Parlametra. Ime
   projekta `parlameter-komen` loči podatkovne nosilce od prejšnje namestitve.

   ```sh
   mkdir -p parlacards/dist/client
   docker compose -p parlameter-komen up -d db solr parladata
   docker compose -p parlameter-komen exec parladata python manage.py migrate
   docker compose -p parlameter-komen exec parladata python manage.py createsuperuser
   ```

2. V bazo uvozi podatke za Komen. Za osnovno nastavitev v
   [Django adminu](http://localhost:8000/admin/) potrebuješ mandat, krovno organizacijo (`root`), občinski svet (`house`) in
   zapis za župana. Članstvo organizacije naj občinski svet poveže s krovno
   organizacijo v izbranem mandatu. Nato dodaj svetnike in njihova članstva,
   seje, točke, zapisnike in glasovanja glede na razpoložljive podatke. Obnovitev obstoječe baze je opisana v
   [parladata/README.md](./parladata/README.md).
   Uradna vira: [občinski svet](https://www.komen.si/organi-obcine/obcinski-svet/)
   in [arhiv sej](https://www.komen.si/novice/seje-obcinskega-sveta/).
   Samodejni uvoz občinskih objav ni vključen.
   Dodatni uradni viri so zbrani v [seznamu virov](./docs/viri-obcina-komen.md).

3. Ustvari lokalno datoteko `compose.override.yaml` poleg `compose.yaml`.
   Dodaj `/compose.override.yaml` v `.git/info/exclude`, da datoteka ostane lokalna.
   Pod `services.parlasite.environment` vpiši ID-je iz
   **baze Parladata za Komen**: `PARLASITE_LEADER_ID` (oseba župana),
   `PARLASITE_ROOT_ORG_ID` (občinski svet, `house`) in
   `PARLASITE_MANDATE_ID` (mandat). ID-je najdeš v naslovih strani za urejanje
   posameznih zapisov v adminu. `PARLASITE_DEFAULT_CARD_DATE` pusti prazno, če
   naj kartice ne uporabljajo fiksnega presečnega datuma.

   ```sh
   docker compose -p parlameter-komen up -d
   ```

   Spletno mesto je na http://localhost:3066, API na http://localhost:8000,
   kartice na http://localhost:3000 in statične datoteke na http://localhost:8080.
   Razvojni strežnik kartic s sprotnim osveževanjem je na http://localhost:3001.
   Za ponovno gradnjo vdelanih kartic po spremembah prevodov zaženi
   `docker compose -p parlameter-komen restart parlacards`.

Za produkcijo je treba določiti domene, podatkovno zbirko in nastavitve za
namestitev. `kustomize/` vsebuje izvorne predloge, ne produkcijskih nastavitev za
Komen.

## Varnostna kopija lokalne baze

Kopija PostgreSQL vsebuje uvožene podatke in uporabniške račune. Hrani jo
zunaj repozitorija, v mapi, dostopni samo skrbniku:

```sh
umask 077
mkdir -p "$HOME/parlameter-backups"
backup="$HOME/parlameter-backups/komen-$(date -u +%Y%m%dT%H%M%SZ).dump"
docker compose exec -T db pg_dump -U postgres -Fc parladata > "$backup" && \
  docker compose exec -T db pg_restore --file=/dev/null < "$backup" && \
  sha256sum "$backup" > "$backup.sha256"
```

Če za zagon uporabljaš `docker compose -p IME`, uporabi isto ime tudi pri
izvozu. Kopija ne vsebuje datotek iz medijske shrambe ali lokalnih nastavitev iz `compose.override.yaml`;
po potrebi jih shrani ločeno. Pred obnovitvijo produkcijske baze najprej
preizkusi obnovitev v ločeni bazi.

## Developing individual cards

First open a separate terminal and go to the parlacards folder:

```sh
cd parlacards
```

There are two options for running `parlacards` depending on what you want to do:

#### a) development

```sh
# start a development server (with hot reload and good dev experience, but doesnt work within parlasite)
npm run dev
```

#### b) serving built cards that work inside parlasite

```sh
# build the cards
VITE_PARLASSETS_URL=http://localhost:8080 \
npm run build

# serve the built cards
VITE_PARLASSETS_URL=http://localhost:8080 \
VITE_PARLACARDS_URL=http://localhost:3000 \
VITE_PARLASITE_URL=http://localhost:3066 \
VITE_PARLADATA_URL=http://localhost:8000/v3 \
npm run start
```

> [!NOTE]
> Make sure `parlacards/dist/client` folder exists before running docker compose to prevent permission issues!

---

### More development instructions for each part of Parlameter

For parladata see [parladata/README.md](./parladata/README.md)

For parlacards see [parlacards/README.md](./parlacards/README.md)

For parlasite see [parlasite/README.md](./parlasite/README.md)

For parlassets see [parlassets/README.md](./parlassets/README.md)

---

## Notes on translations

Integration with our weblate instance for translations is enabled on this repo.

The base language for translations is `en`.

The following components are added:

- parlasite - `defaults.json`, `sitemap.json`
- parlacards - `defaults.yaml`
- parlacards - card specific `.yaml` files are automatically picked up when pushed to the `dev` branch

## Adding new translation files or keys

**When adding new translation keys/files only add them for `en`. Weblate will create a PR when translations for other languages are created.**
