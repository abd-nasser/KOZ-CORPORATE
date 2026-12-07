# Configuration AWS S3

## Architecture

- `kozeo-static-s3` contient les fichiers statiques de Django sous `static/` et les médias publics sous `media/`.
- `kozeo-media-private-s3` contient les documents clients (`documents/...`) et les signatures (`signatures/...`). Leurs URLs sont signées et expirent après cinq minutes.
- Sans `AWS_S3_ENABLED=true`, les fichiers continuent d'être stockés localement. Les clés AWS ne doivent jamais être enregistrées dans le dépôt.

## Variables d'environnement

À définir sur le serveur, par exemple dans le fichier d'environnement ignoré par Git :

```dotenv
AWS_S3_ENABLED=true
AWS_STORAGE_REGION=eu-north-1
AWS_PUBLIC_MEDIA_BUCKET_NAME=kozeo-static-s3
AWS_PRIVATE_MEDIA_BUCKET_NAME=kozeo-media-private-s3
AWS_ACCESS_KEY_ID=<identifiant fourni par AWS>
AWS_SECRET_ACCESS_KEY=<secret fourni par AWS>
```

Il est préférable d'utiliser un rôle IAM sur le serveur plutôt que des clés permanentes. Le bucket public doit autoriser la lecture des objets de médias/statics; le bucket privé doit conserver le blocage de l'accès public. L'identité IAM de l'application doit être autorisée à lire, déposer et supprimer les objets nécessaires dans ces deux buckets.

## Déploiement

1. Construire l'image avec la dépendance ajoutée et s'assurer que les politiques des buckets et l'accès IAM sont configurés.
2. Tant que l'application utilise encore le stockage local, sauvegarder et copier les documents existants comme décrit dans la section suivante.
3. Après avoir vérifié la copie, définir `AWS_S3_ENABLED=true` dans `.env.prod`, puis recréer les conteneurs applicatifs afin qu'ils reçoivent cette variable :

   ```sh
   docker compose up -d --force-recreate web celery_worker
   ```

4. Exécuter les migrations et envoyer les fichiers statiques vers S3 depuis le conteneur web :

   ```sh
   docker compose exec web python manage.py migrate
   docker compose exec web python manage.py collectstatic --noinput
   ```

   Répéter `collectstatic` après les mises à jour des fichiers statiques. Il doit être exécuté avec `AWS_S3_ENABLED=true`.
5. Nginx ne doit plus servir `/static/` ni `/media/` depuis les volumes locaux. La configuration du dépôt renvoie 404 pour ces anciens chemins sur le domaine de l'application; les pages doivent utiliser les URLs S3 générées par Django.
6. La politique CSP de Nginx doit autoriser les domaines S3 utilisés par les buckets pour les types de ressources chargés par le navigateur (images, scripts, styles, polices, vidéos et documents intégrés). La configuration du dépôt les autorise. Si le navigateur signale encore une erreur CORS, vérifier la configuration CORS du bucket pour les origines du site.

Nginx conserve le proxy HTTPS vers Django et la limite `client_max_body_size 100M`, nécessaire aux uploads reçus par l'application. Il ne sert plus les dossiers locaux `/static/` ou `/media/` : les URLs retournées par Django pointent directement vers S3.

## Copier les documents déjà présents en production

Les fichiers sur disque se trouvent dans `src/media/` (le `MEDIA_ROOT` configuré par Django). Les noms enregistrés dans la base restent identiques après la copie : pas de mise à jour des lignes de la base ni de migration de données nécessaire.

1. Vérifier la sauvegarde du dossier `media/` et configurer AWS CLI sur le serveur avec l'identité IAM de l'application. Ne jamais coller les clés dans une commande ou un fichier versionné.
2. Tant que l'application utilise encore le stockage local, lancer d'abord une simulation depuis `src/` :

   ```sh
   aws s3 sync media/documents/ s3://kozeo-media-private-s3/documents/ --region eu-north-1 --dryrun
   aws s3 sync media/signatures/ s3://kozeo-media-private-s3/signatures/ --region eu-north-1 --dryrun
   ```

3. Vérifier que les chemins proposés sont bien ceux des seuls documents privés, puis refaire les commandes sans `--dryrun` :

   ```sh
   aws s3 sync media/documents/ s3://kozeo-media-private-s3/documents/ --region eu-north-1
   aws s3 sync media/signatures/ s3://kozeo-media-private-s3/signatures/ --region eu-north-1
   ```

   Ces commandes ne suppriment pas les objets présents sur S3. Ne pas ajouter `--delete`.
4. Vérifier les objets copiés avec `aws s3 ls s3://kozeo-media-private-s3/documents/ --recursive` et le même contrôle pour `signatures/`. Tester ensuite dans l'application l'ouverture d'un document existant : l'URL privée doit être signée.
5. Pour éviter qu'un fichier soit ajouté sur le serveur pendant la copie, suspendre temporairement les nouveaux téléversements pendant la copie finale. Activer ensuite S3 et redémarrer l'application. Garder la copie locale en sauvegarde jusqu'à validation complète.

Copier les médias publics séparément, uniquement après avoir identifié les répertoires qui ne contiennent aucun document sensible. Ils vont sous le préfixe `media/` du bucket public. **Ne jamais synchroniser tout le dossier `media/` vers le bucket public** : il contient des pièces d'identité, justificatifs et autres fichiers sensibles.

## Vérifications de sécurité

- Vérifier que le bucket privé bloque l'accès public et que ses objets ne peuvent être lus que par l'application ou via des URLs signées.
- Le bucket public ne doit contenir que des fichiers destinés à être consultés publiquement.
- Ne pas transmettre les clés AWS dans le chat, les logs, les commits ou les fichiers versionnés.
