# Rental Reconcile : Location Relue

![Rental Reconcile](docs/banner.svg)

Un registre de rapprochement des dommages, des frais et de
l'utilisation du parc pour les exploitants indépendants de
location de voitures (idée nº 490 du bassin d'idées du
programme d'idées de revenus OVIA). La marge d'un exploitant
fuit dans l'écart entre la voiture qui est partie, la voiture
qui est revenue et les frais qui ont réellement été perçus :
des dommages discutés de mémoire, des frais de péage et de
contraventions qui arrivent des semaines après le départ du
locataire, des écarts de carburant et de kilométrage jamais
facturés, et des voitures immobilisées au mauvais endroit.
Rental Reconcile lit les dossiers propres de l'exploitant et
clôture chaque location contre sa propre convention. Le
registre produit un seul artefact : un **registre daté**
(Markdown et JSON) qui tient les locations clôturées sans
écart, les dossiers de dommages ouverts, les frais appariés
et non appariés, les jours d'inactivité par lieu, les
signalements de validité des documents, et les dollars
facturés à la clôture que le travail manuel au comptoir
facture tard ou jamais.

Bibliothèque standard Python uniquement. Local seulement :
des fichiers en entrée, des fichiers en sortie, rien n'est
envoyé nulle part et aucun système de location n'est appelé.

## Ce que le registre calcule

| Domaine | Règle |
|---|---|
| Kilométrage excédentaire | Kilomètres parcourus (odomètre au retour moins odomètre au départ) moins les kilomètres que la convention inclut, plancher à zéro, tarifés au taux par kilomètre de la carte de tarifs |
| Niveau de carburant ou de charge | Niveau au départ moins niveau au retour, plancher à zéro (une voiture rendue plus pleine n'est jamais créditée), tarifé au prix unitaire de carburant de la carte de tarifs |
| Dossiers de dommages | Un dossier de retour qui porte une marque que le dossier de départ ne porte pas ouvre un dossier de dommages énumérant exactement ces nouvelles marques, dans les mots mêmes du dossier de retour |
| Appariement des frais | Un frais de péage, de contravention ou de stationnement s'apparie à la location de la même voiture dont la période (dates de début et de fin comptées toutes les deux) couvre la date encourue ; la date de réception n'y prend jamais part |
| Utilisation du parc | Dans la fenêtre d'observation (du début de location le plus tôt à la fin de location la plus tardive), les jours loués sont additionnés par voiture ; les jours d'inactivité sont le reste, comptés au lieu où la voiture est revenue la dernière fois |
| Validité des documents | Les éléments par voiture (inspection, immatriculation, pneus, assurance) sont comparés à la date du registre : expiré, ou en voie d'expiration lorsque l'échéance tombe le jour de la date du registre ou dans les 30 jours qui suivent |

La comparaison des marques de dommages est déterministe et
documentée dans `rental_reconcile/model.py` : les marques
sont séparées sur « ; », mises en minuscules, débarrassées
de leurs accents et leurs espaces sont resserrés, de sorte
que la même marque écrite de deux façons au comptoir se
reconnaît toujours elle-même. Les marques ne sont jamais
fusionnées au-delà : « scratch: rear bumper » et « scratch:
rear door » restent des marques différentes, parce que les
fusionner inventerait un état que les dossiers ne prouvent
pas.

Règle de non-invention : un champ que l'entrée laisse vide
reste vide dans le dossier. Un relevé d'odomètre manquant
signifie que la ligne de kilométrage **n'est pas calculée**
et le registre le dit ; elle ne se lit jamais comme zéro
kilomètre parcouru ni zéro dollar dû. Un frais qu'aucune
location ne couvre est énuméré comme non apparié et n'est
jamais apparié de force à la location la plus proche, parce
qu'une mauvaise attribution facture le mauvais locataire.
Lorsque deux locations d'une même voiture couvrent toutes
les deux la date d'un frais, la location commencée le plus
tôt le prend et le registre note le chevauchement ; un frais
est apparié à au plus une location, de sorte qu'aucun dollar
n'est compté deux fois.

## Formats d'entrée

Quatre fichiers, tous les formats documentés champ par champ
dans `rental_reconcile/model.py`.

**CSV des locations** (ligne d'en-tête requise) :

```
operator, rental_id, car_id, location_out, location_in,
renter_ref, start_date, end_date, status, km_included,
odo_out, odo_in, fuel_out, fuel_in, damage_out, damage_in
```

- `status` : `closed` une fois la voiture revenue et la
  convention réglée ; tout autre statut se lit comme encore
  ouvert, et les locations ouvertes ne reçoivent aucun
  calcul de clôture.
- `km_included` : total des kilomètres que la convention
  inclut. Vide signifie que l'entrée n'énonce aucun plafond,
  donc aucun excédent n'est calculé.
- `fuel_out` / `fuel_in` : niveau de carburant ou de charge
  dans l'unité propre de la voiture (litres, pourcentage,
  huitièmes de réservoir), tel qu'enregistré au comptoir ;
  la carte de tarifs tarife une unité.
- `damage_out` / `damage_in` : marques d'état séparées par
  « ; », par exemple `scratch: rear bumper; dent: left front door`.
  Vide signifie qu'aucune marque n'a été enregistrée.

**CSV des frais** :

```
operator, charge_id, car_id, charge_type, amount,
incurred_date, received_date
```

**CSV des documents** (facultatif) :

```
operator, car_id, item, expiry_date
```

**Carte de tarifs**, en JSON ou en CSV clé,valeur :

```json
{"per_km_rate": 0.30, "fuel_unit_price": 2.00}
```

Les tarifs sont ceux de l'exploitant, lus depuis le fichier
propre de l'exploitant. Un tarif que le fichier n'énonce pas
laisse la ligne de clôture correspondante non calculée plutôt
que tarifée à un taux supposé.

## Exécution

```
python -m rental_reconcile rentals.csv charges.csv \
    --rates rate-card.json --documents documents.csv \
    --out ./out --today 2026-12-13
```

`--documents` est facultatif ; sans lui, le registre ne porte
aucune section de validité des documents. `--today` fixe la
date du registre et le compte à rebours des validités (par
défaut : la date réelle du jour). Les lignes sont regroupées
par `operator`, et une paire de registres (`.md` et `.json`)
est écrite par exploitant.

Démo, sur le portefeuille d'exemple fictif dans `samples/`
(exploitant « Location Boreale », carte de tarifs à 0,30 $
par kilomètre excédentaire et 2,00 $ par unité de carburant,
date de registre 2026-12-13) :

```
python -m rental_reconcile samples/rentals-sample.csv \
    samples/charges-sample.csv --rates samples/rate-card.json \
    --documents samples/documents-sample.csv \
    --out out --today 2026-12-13
```

Résultat : 6 locations lues, 5 clôturées, **4 clôturées sans
écart**, 1 encore ouverte, **1 dossier de dommages** ouvert,
**3 frais appariés (103,75 $)**, **2 non appariés
(33,75 $)**, **66,00 $ facturés à la clôture** (30,00 $ de
kilométrage, 36,00 $ de carburant), **41 jours
d'inactivité** dans la fenêtre de 15 jours (19 à l'aéroport
de Montréal, 22 à Québec), et 2 signalements de documents
(une immatriculation expirée, un élément de pneus en voie
d'expiration).

Tests : `python -m unittest discover -s tests` depuis ce
répertoire. 40 tests couvrent les calculs de clôture, la
détection des dommages, l'appariement et le non-appariement
des frais, les totaux de jours d'inactivité par voiture et
par lieu, les signalements de validité aux bords de la
fenêtre, la validation des chargeurs, un parc propre qui
produit zéro constat, et les chiffres de la démo ci-dessus,
de sorte que le README et le registre ne peuvent jamais
dériver l'un de l'autre.

## Limites honnêtes

- **Entrée CSV seulement.** Rien ne se connecte à une
  plateforme de location, à un système de réservation ni à
  un processeur de paiement. Un flux en direct depuis le
  système propre d'un exploitant est une couche ultérieure.
- **Aucune comparaison de photos.** La couche CUDA de la
  spécification, qui compare les ensembles de photos de
  départ et de retour sur les retours d'un parc pour
  pré-signaler les écarts d'état, n'est pas incluse. La
  détection des dommages travaille ici sur les seules
  marques d'état écrites, exactement telles qu'enregistrées.
- **Une personne inspecte chaque dossier de dommages.** Le
  registre assemble le dossier à partir des deux dossiers
  d'état ; il ne décide rien sur la responsabilité, le coût
  de réparation ni ce qu'un locataire doit pour un dommage.
- **L'appariement ne vaut que ce que valent les dossiers.**
  Un frais encouru pendant une location que l'entrée ne
  contient pas, ou contre un identifiant de voiture écrit
  différemment dans les deux fichiers, aboutit dans la liste
  des non appariés pour qu'une personne le place. C'est
  délibéré : le registre préfère énumérer un frais sans
  attribution plutôt que le facturer au mauvais locataire.
- **L'utilisation du parc est une arithmétique de fenêtre,
  pas une vérité de disponibilité.** Les jours qu'une
  voiture a passés en nettoyage, en réparation ou en retenue
  pour dommages comptent comme inactifs, sauf si le fichier
  des locations dit le contraire ; le registre totalise ce
  que les dossiers montrent et étiquette la fenêtre utilisée.
- Les décisions de location, de tarifs et de parc restent à
  l'exploitant, jamais à la machine.
