# Comprendre la configuration AWS S3 du projet

Ce guide explique les changements de stockage AWS S3 ajoutés au projet. Le guide opérationnel pour préparer les buckets et copier les anciens fichiers se trouve dans [aws_s3_configuration.md](./aws_s3_configuration.md).

## 1. L'idée générale

Django doit savoir où enregistrer chaque fichier envoyé par un utilisateur. En développement, il peut le garder sur le disque du serveur. Avec S3 activé, il l'envoie à AWS.

Le projet utilise deux buckets, c'est-à-dire deux espaces de rangement séparés :

| Bucket | Utilisation | Accès attendu |
|---|---|---|
| `kozeo-static-s3` | Fichiers statiques du site et médias qui peuvent être affichés publiquement | Public seulement pour les fichiers prévus pour l'être |
| `kozeo-media-private-s3` | Pièces justificatives des clients et signatures | Privé; accès par l'application avec des liens temporaires signés |

Cette séparation est importante : une carte d'identité ne doit jamais être envoyée dans le même espace public que le logo du site.

## 2. Fichiers modifiés ou créés

### `requirements.txt`

La dépendance `django-storages[s3]==1.14.6` a été ajoutée.

- `django-storages` fournit à Django un backend capable de stocker des fichiers sur S3.
- L'option `[s3]` installe aussi `boto3`, la bibliothèque Python utilisée pour communiquer avec AWS.

### `src/koz_flow/settings.py`

Les nouveaux paramètres sont lus depuis l'environnement du serveur, pas depuis du code contenant des secrets :

| Paramètre | Rôle | Valeur par défaut |
|---|---|---|
| `AWS_S3_ENABLED` | Active ou non l'utilisation de S3 | `false` |
| `AWS_STORAGE_REGION` | Région AWS des buckets | `eu-north-1` |
| `AWS_PUBLIC_MEDIA_BUCKET_NAME` | Nom du bucket pour les fichiers publics | `kozeo-static-s3` |
| `AWS_PRIVATE_MEDIA_BUCKET_NAME` | Nom du bucket privé | `kozeo-media-private-s3` |

`AWS_S3_ENABLED` accepte `1`, `true` ou `yes` (sans tenir compte des majuscules). En dehors de ces valeurs, S3 reste désactivé et Django utilise le stockage local habituel. Cela permet de développer sans envoyer les fichiers vers AWS.

Quand S3 est activé, le réglage `STORAGES` définit deux espaces de stockage :

- `default` envoie les médias ordinaires au bucket public, dans le préfixe `media/`.
- `staticfiles` envoie les fichiers statiques de Django au même bucket, dans le préfixe `static/`.

Les URLs publiques deviennent donc de la forme `https://<bucket>.s3.<région>.amazonaws.com/media/...` ou `/static/...`.

Dans ces réglages, `querystring_auth=False` signifie que les URLs publiques ne sont pas signées. `default_acl=None` évite de demander une ACL par objet : les règles d'accès doivent être définies correctement sur le bucket. `file_overwrite=False` demande au stockage de ne pas écraser un fichier existant en cas de nom identique.

L'option `custom_domain` fixe explicitement le domaine régional S3 pour les URLs produites par le backend, par exemple `kozeo-static-s3.s3.eu-north-1.amazonaws.com`. C'est utile car `{% static %}` appelle l'URL du backend de stockage; régler `STATIC_URL` seul ne garantit pas que le backend S3 utilisera cette même adresse.

### `src/koz_flow/storage_backends.py` — nouveau fichier

Ce fichier définit `PrivateMediaStorage`, le stockage des fichiers confidentiels :

- Si `AWS_S3_ENABLED` est vrai, il utilise le bucket privé et la région configurée.
- Sinon, il enregistre les fichiers sous `MEDIA_ROOT` sur le disque local.
- Il demande des URLs signées (`querystring_auth=True`) qui expirent au bout de 300 secondes, soit cinq minutes.
- Il utilise explicitement l'endpoint régional et l'adressage virtuel S3 pour que l'URL signée cible le domaine régional du bucket, autorisé par la CSP Nginx.
- Il délègue à Django/S3 les opérations usuelles : ouvrir, enregistrer, supprimer, vérifier l'existence, obtenir la taille et créer l'URL.
- `@deconstructible` permet à Django de décrire cette classe dans les migrations.

Le stockage privé n'a pas de préfixe global supplémentaire : `upload_to` détermine directement le chemin dans le bucket. Par exemple, un document peut avoir une clé S3 comme `documents/2026/12/06/nom-du-fichier.pdf`.

### `src/client_app/models.py`

Une instance de `PrivateMediaStorage` est créée, puis passée avec `storage=private_media_storage` aux 28 fichiers confidentiels du modèle `Documents`. Le dossier `upload_to='documents/%Y/%m/%d/'` conserve un rangement par date.

Les champs concernés sont :

- Identité et domicile : `cni_passeport`, `justificatif_domicile`.
- Emploi et revenus : `attestation_non_engagement`, `contrat_travail`, `attestation_travail`.
- Banque : `relevé_bancaire`, `specimen_signature`.
- Bulletins de paie : `bulletin_1`, `bulletin_2`, `bulletin_3`.
- Géolocalisation : `plan_geolocalisation`.
- Autres justificatifs : `certificat_presence`, `garanties`, `recu_acompte`, `fiche_demande`.
- Pièces d'entreprise et KYC : `formulaire_kyc`, `consentement_bic`, `extrait_rccm_ifu`, `statuts_enregistres`, `attestation_regularite_fiscale`, `pieces_identite_signataires`, `pieces_beneficiaires_effectifs`, `cv_promoteur_gerant`, `etats_financiers_1`, `etats_financiers_2`, `etats_financiers_3`, `plan_affaires`, `reglement_interieur`.

Les options déjà présentes comme `blank=True`, `null=True`, `verbose_name` et `help_text` gardent leur rôle. Elles ne rendent pas un fichier public ou privé : c'est l'option `storage` qui choisit son emplacement.

### `src/commercial_app/models.py`

Le champ `Offre.signature_client` utilise lui aussi `PrivateMediaStorage`. Son chemin reste `signatures/`, donc les objets sont rangés sous `signatures/` dans le bucket privé lorsque S3 est activé.

Les autres champs de fichiers du projet, qui ne déclarent pas explicitement un stockage privé, utilisent le stockage `default`. Avec S3 activé, ils sont donc dirigés vers le bucket public. Il faut vérifier que seuls des fichiers réellement publics y sont envoyés.

### `nginx.conf`, `docker-compose.yml` et le template de base

- Nginx ne sert plus `/static/` et `/media/` depuis les disques locaux. Il répond 404 à ces anciens chemins sur le domaine du site; les URLs générées par Django pointent directement vers S3.
- Les montages des volumes statiques et médias ont été retirés du conteneur Nginx. Ils restent montés sur les conteneurs applicatifs pour le mode local/de secours.
- La politique CSP (Content Security Policy) autorise les deux domaines S3 pour les types de ressources concernés. Sans cette autorisation, le navigateur peut bloquer des images, scripts, styles, polices, vidéos ou documents même si leurs objets sont présents dans S3.
- L'image Open Graph du template de base utilise maintenant directement `{% static %}`. En production, la balise reçoit donc l'URL S3 complète au lieu de préfixer cette URL avec le domaine du site.
- Le proxy HTTPS, le proxy vers Django et `client_max_body_size 100M` restent en place. Les envois de fichiers passent encore par Django et Nginx avant d'être stockés sur S3.

### Migrations Django

Deux migrations ont été créées :

- `src/client_app/migrations/0015_alter_documents_attestation_non_engagement_and_more.py`
- `src/commercial_app/migrations/0022_alter_offre_signature_client.py`

Elles indiquent à Django quel stockage associer aux champs concernés. Elles ne copient pas les fichiers existants, ne changent pas leur contenu et ne remplacent pas la copie de fichiers décrite dans le guide de déploiement.

## 3. Identifiants AWS et variables du serveur

Les clés AWS ne sont pas écrites dans les fichiers Python, les migrations ou ce dépôt. Boto3 les récupère depuis l'environnement ou le rôle IAM du serveur.

Le serveur doit avoir les paramètres de bucket/région et une identité AWS autorisée. En production, un rôle IAM attaché au serveur est à privilégier quand cette option est disponible. Si des clés sont utilisées, elles doivent rester dans la configuration secrète du serveur et ne jamais être envoyées dans une conversation, un commit ou les logs.

Les buckets doivent aussi être configurés comme prévu : le bucket privé doit bloquer l'accès public; le bucket public ne doit contenir que des fichiers destinés au public. `default_acl=None` ne rend pas un bucket privé ou public à lui seul : ce sont les politiques et paramètres AWS du bucket qui contrôlent cet accès.

## 4. Ce que la migration ne fait pas

Changer le stockage d'un champ ne déplace pas rétroactivement les fichiers. La base conserve, par exemple, le nom `documents/2026/12/06/fichier.pdf`; après activation de S3, Django cherchera ce nom dans le bucket privé. Si l'objet n'y a pas été copié, le document ne sera pas disponible.

Il faut donc, avant d'activer S3 en production :

1. Sauvegarder les médias existants.
2. Copier `media/documents/` et `media/signatures/` dans les chemins correspondants du bucket privé.
3. Vérifier la copie et tester l'accès à quelques documents dans l'application.
4. Activer `AWS_S3_ENABLED=true`, puis redémarrer l'application.

Les commandes avec `--dryrun` montrent ce qui serait copié, sans effectuer la copie. Ne pas mettre les documents privés dans le bucket public et ne pas ajouter `--delete` lors de la synchronisation.

## 5. Sécurité, fonctionnement et coûts

- Une URL signée privée fonctionne temporairement; elle ne doit pas être enregistrée comme URL permanente ni partagée comme un lien public.
- S3 est un stockage d'objets, pas un disque local. Un code qui suppose qu'un fichier S3 possède un chemin physique local doit être vérifié.
- Garder le chiffrement en transit et au repos activé, limiter les permissions IAM aux buckets et actions nécessaires, et conserver le blocage d'accès public sur le bucket privé.
- Les fichiers stockés, les requêtes S3, le transfert des données et la journalisation/les métriques AWS peuvent entraîner des coûts.
- La surveillance des accès (CloudTrail data events, journaux d'accès et métriques CloudWatch) est utile, mais certaines options de journalisation et de métriques peuvent aussi être facturées.

## 6. Explication pour un enfant de 10 ans

Imagine deux armoires :

- La première est dans le couloir. On peut y mettre les affiches et les images que tout le monde a le droit de voir.
- La deuxième est fermée à clé. On y met les papiers importants des clients. Le site peut ouvrir la porte pour une personne autorisée, mais seulement avec une clé qui ne marche pas longtemps.

Quand `AWS_S3_ENABLED` vaut `false`, Django garde les fichiers dans l'armoire locale du projet. Quand il vaut `true`, Django utilise les armoires AWS. Le réglage `storage=private_media_storage` dit : « ce fichier doit aller dans l'armoire fermée ». Les autres fichiers utilisent l'armoire publique par défaut.

Les migrations apprennent à Django quelle armoire choisir pour les nouveaux fichiers. Elles ne transportent pas les anciens papiers : il faut les copier séparément, vérifier qu'ils sont bien arrivés, puis allumer le nouveau rangement.
