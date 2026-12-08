# Récapitulatif de la configuration AWS S3 en production

Ce document reprend les changements effectués et les vérifications faites pendant la mise en place de S3 pour KOZ Corporate.

## 1. Architecture retenue

La région utilisée est `eu-north-1`.

| Bucket | Contenu | Accès |
|---|---|---|
| `kozeo-static-s3` | Fichiers statiques du site sous `static/`, médias publics sous `media/` | Lecture publique des contenus prévus pour le site |
| `kozeo-media-private-s3` | Documents clients sous `documents/`, signatures sous `signatures/` | Privé; l'application génère des URLs signées temporaires |

Les URLs des objets privés expirent après cinq minutes. Les documents sensibles ne doivent jamais être copiés dans `kozeo-static-s3`.

## 2. Changements apportés au projet

### Dépendances et stockage Django

- Ajout de `django-storages[s3]==1.14.6` à `requirements.txt`; l'extra S3 installe également `boto3`.
- Ajout du réglage `AWS_S3_ENABLED`, désactivé par défaut pour conserver le stockage local en développement.
- Ajout de paramètres d'environnement pour la région et les noms des deux buckets.
- Configuration de `STORAGES` : les fichiers statiques sont enregistrés sous `static/` et les médias publics sous `media/` dans le bucket public.
- Ajout de `custom_domain` pour forcer le domaine S3 régional. Sans cela, `{% static %}` produisait une URL globale `.s3.amazonaws.com`, même si `STATIC_URL` indiquait la région.
- Création de `src/koz_flow/storage_backends.py` avec `PrivateMediaStorage`. Il garde les fichiers sur disque lorsque S3 est désactivé et les place dans le bucket privé lorsqu'il est activé. Les URLs privées sont signées et régionales.

### Champs privés et migrations

- Les 28 champs de fichiers de `client_app.Documents` utilisent `PrivateMediaStorage`.
- `commercial_app.Offre.signature_client` utilise également le stockage privé.
- Les migrations `client_app.0015` et `commercial_app.0022` enregistrent ces changements de stockage.
- Une migration de modèle change le backend utilisé par Django, mais ne copie pas les fichiers déjà présents sur disque.

### Nginx, Docker et template

- Nginx ne sert plus `/static/` ni `/media/` depuis les volumes locaux; les anciens chemins renvoient 404.
- Les montages des volumes statiques et médias ont été retirés du conteneur Nginx. Les volumes restent utilisés par l'application.
- La CSP Nginx autorise les domaines régionaux des buckets pour les ressources nécessaires au navigateur.
- Le proxy HTTPS vers Django et la limite d'upload de 100 Mo ont été conservés.
- L'URL Open Graph du logo dans `src/templates/base.html` utilise maintenant directement `{% static %}`.

## 3. Configuration et vérifications faites en production

### AWS CLI et identité AWS

- AWS CLI a été installé sur le serveur; `aws --version` a confirmé l'installation.
- La première vérification `aws configure list` ne trouvait aucune clé. Après configuration pour l'utilisateur Linux `root`, `aws sts get-caller-identity` a réussi.
- Les identifiants utilisés par AWS CLI sur l'hôte sont distincts des variables d'environnement reçues par les conteneurs. Ne jamais copier les clés AWS dans ce document, le dépôt, les commandes partagées ou les logs.
- Un rôle IAM attaché au serveur est à privilégier quand l'hébergement le permet.

### Fichiers statiques

- Dans le conteneur `web`, `AWS_S3_ENABLED` a été vérifié à `True`.
- `staticfiles_storage.url(...)` a ensuite produit une URL avec `s3.eu-north-1.amazonaws.com`.
- `python manage.py collectstatic --noinput` a indiqué : **459 fichiers copiés, 3 ignorés à cause de conflits**.
- Un `head-object` authentifié a confirmé la présence du logo dans `kozeo-static-s3/static/images/` et a indiqué le chiffrement serveur `AES256`.
- L'accès anonyme renvoyait d'abord `AccessDenied`. Une fois l'accès public configuré pour les statiques, l'URL d'un JavaScript sous `static/js/` s'est ouverte.

Les 3 conflits signalés par `collectstatic` ne sont pas forcément des erreurs bloquantes, mais il convient d'identifier les chemins concernés si un fichier attendu manque ou si le mauvais fichier est servi.

### Médias publics

- Les fichiers de production se trouvent dans le volume Docker monté sur `/app/media`, et non nécessairement dans `/opt/koz-flow/media`.
- Le volume a été repéré sur l'hôte à `/var/lib/docker/volumes/koz-flow_media_volume/_data`.
- Une simulation `--dryrun` a été faite avec une liste blanche de dossiers publics, sans inclure `documents/` ni `signatures/`.
- La synchronisation réelle des médias publics a ensuite été exécutée. Les sorties fournies montrent notamment des images envoyées sous `media/vehicules_images/`.
- Un `curl -I` sur une image de véhicule sous ce préfixe a retourné `HTTP/1.1 200 OK` et `x-amz-server-side-encryption: AES256`.

Les dossiers publics synchronisés sont ceux présents dans le volume parmi : `videos`, `services`, `actualites`, `produits`, `marques`, `vehicules`, `marques_produits`, `categories`, `type_vehicule_images` et `vehicules_images`. Les médias publics sont sous le préfixe S3 `media/`.

## 4. État de la migration des documents privés

Une simulation de synchronisation a montré que les fichiers du volume sous `documents/` seraient envoyés vers `s3://kozeo-media-private-s3/documents/`, en préservant les sous-dossiers par date. Le texte de la simulation contenait `(dryrun)`, donc cette exécution n'effectuait aucun transfert.

La confirmation de la commande de synchronisation réelle des documents privés n'apparaît pas dans les sorties partagées. Avant de considérer cette migration terminée :

1. Vérifier si la copie réelle a été exécutée. Si non, faire d'abord une dernière simulation, puis relancer sans `--dryrun` :

   ```sh
   MEDIA_PATH=/var/lib/docker/volumes/koz-flow_media_volume/_data
   aws s3 sync "$MEDIA_PATH/documents/" s3://kozeo-media-private-s3/documents/ --region eu-north-1 --dryrun
   ```

   Après vérification des chemins, exécuter :

   ```sh
   aws s3 sync "$MEDIA_PATH/documents/" s3://kozeo-media-private-s3/documents/ --region eu-north-1
   ```

2. Vérifier les objets avec l'identité autorisée, par exemple :

   ```sh
   aws s3 ls s3://kozeo-media-private-s3/documents/ --recursive
   ```

3. Tester l'ouverture d'un ancien document depuis l'application. L'URL doit être signée et temporaire.
4. Conserver le volume Docker comme sauvegarde tant que les tests ne sont pas terminés.

Le dossier `signatures/` doit être synchronisé séparément vers `s3://kozeo-media-private-s3/signatures/` s'il existe et contient des fichiers locaux.

## 5. Sécurité à conserver

- Garder le blocage d'accès public activé sur `kozeo-media-private-s3`; ne pas créer de lecture publique pour `documents/*` ou `signatures/*`.
- Dans le bucket public, limiter la lecture aux préfixes réellement destinés à être publics (`static/` et les médias publics validés). Ne pas autoriser tout le bucket par réflexe.
- Ne pas utiliser `--delete` pour ces synchronisations.
- Garder les clés hors du dépôt et préférer un rôle IAM ou un stockage de secrets adapté aux identifiants de longue durée.
- Les accès S3, les requêtes et les transferts de données peuvent entraîner des coûts.

## 6. Points restants à contrôler

- Tester les pages de production avec un rechargement forcé et vérifier la console du navigateur pour les erreurs CSP ou les ressources manquantes.
- Identifier les 3 conflits `collectstatic` si l'un des fichiers concernés n'est pas à jour.
- Confirmer que la synchronisation réelle des documents privés a été exécutée et qu'un document ancien s'ouvre via l'application.
- **Important :** dans le code inspecté, `DEBUG = True` reste fixé dans `src/koz_flow/settings.py`. Vérifier et corriger ce réglage pour la production; ne pas exposer les pages d'erreur détaillées de Django.
- Les tests locaux effectués ont inclus `manage.py check` avec S3 activé et `git diff --check`; le contrôle Django n'a signalé aucun problème. Le CLI Nginx et Docker Compose n'étaient pas disponibles dans l'environnement local pour valider ces configurations localement.
