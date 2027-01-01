from pathlib import Path
from decouple import config
from datetime import timedelta

BASE_DIR = Path(__file__).resolve().parent.parent

import os

SECRET_KEY = config('SECRET_KEY')
DEBUG = config('DEBUG', default=False, cast=bool)
# Pas de « * » par défaut : évite l'attaque par en-tête Host. En ligne, Render ajoute son hôte (ci-dessous).
ALLOWED_HOSTS = [h.strip() for h in config('ALLOWED_HOSTS', default='localhost,127.0.0.1').split(',') if h.strip()]

# Render fournit le nom d'hôte public du service : on l'autorise automatiquement.
RENDER_EXTERNAL_HOSTNAME = os.environ.get('RENDER_EXTERNAL_HOSTNAME')
if RENDER_EXTERNAL_HOSTNAME and RENDER_EXTERNAL_HOSTNAME not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append(RENDER_EXTERNAL_HOSTNAME)

# Render définit la variable RENDER. Elle dit si l'on peut croire l'en-tête CF-Connecting-IP
# (config/middleware.py) ; ne pas la définir ailleurs.
SUR_RENDER = bool(os.environ.get('RENDER'))

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'rest_framework',
    'rest_framework_simplejwt',
    'rest_framework_simplejwt.token_blacklist',
    'corsheaders',
    'pgvector.django',
    'authentification',
    'juridique',
    'documents',
]

MIDDLEWARE = [
    # En premier : toutes les limites par adresse dépendent de lui.
    'config.middleware.AdresseReelleMiddleware',
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'corsheaders.middleware.CorsMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    # Code reçu par email exigé pour l'administration et /gestion/ (double authentification des comptes staff).
    'authentification.deux_facteurs.DeuxFacteursMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'config.middleware.EnTetesSecuriteMiddleware',
]

ROOT_URLCONF = 'config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

# DATABASE_URL (hébergement : Render, Neon...) en priorité, sinon DB_* (Docker / local).
if os.environ.get('DATABASE_URL'):
    import dj_database_url
    DATABASES = {'default': dj_database_url.config(conn_max_age=60, conn_health_checks=True)}
else:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.postgresql',
            'NAME': config('DB_NAME'),
            'USER': config('DB_USER'),
            'PASSWORD': config('DB_PASSWORD'),
            'HOST': config('DB_HOST', default='localhost'),
            'PORT': config('DB_PORT', default='5432'),
            'OPTIONS': {
                'connect_timeout': 10,
            },
        }
    }

AUTH_USER_MODEL = 'authentification.User'

# Règles vérifiées par validate_password() : inscription, changement et réinitialisation.
# Sans cette liste, la fonction était bien appelée mais acceptait tout.
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': f'django.contrib.auth.password_validation.{regle}'} for regle in (
        'UserAttributeSimilarityValidator',  # trop proche de l'adresse email
        'MinimumLengthValidator',            # moins de 8 caractères
        'CommonPasswordValidator',           # parmi les 20 000 plus utilisés au monde
        'NumericPasswordValidator',          # que des chiffres
    )
] + [{'NAME': 'authentification.validateurs.MotDePasseFuiteValidator'}]  # déjà publié dans une fuite
# Contrôle en ligne (Pwned Passwords) : actif en production, coupé sur un PC et pendant les tests.
VERIFIER_MOTS_DE_PASSE_FUITES = config('VERIFIER_MOTS_DE_PASSE_FUITES', default=not DEBUG, cast=bool)

REST_FRAMEWORK = {
    'EXCEPTION_HANDLER': 'config.erreurs.gerer_erreur',
    # Les trois lecteurs habituels de DRF ; le JSON refuse proprement un texte imbriqué à l'infini.
    'DEFAULT_PARSER_CLASSES': (
        'config.parseurs.JSONParserSur',
        'rest_framework.parsers.FormParser',
        'rest_framework.parsers.MultiPartParser',
    ),
    'DEFAULT_AUTHENTICATION_CLASSES': (
        'rest_framework_simplejwt.authentication.JWTAuthentication',
    ),
    'DEFAULT_PERMISSION_CLASSES': (
        'rest_framework.permissions.IsAuthenticated',
    ),
    'DEFAULT_THROTTLE_CLASSES': [
        'config.limites.LimiteAnonyme',
        'config.limites.LimiteUtilisateur',
    ],
    'DEFAULT_THROTTLE_RATES': {
        'anon': '20/hour',
        'user': '200/hour',
        'login': '5/minute',        # par adresse IP et par compte
        'login_ip': '20/minute',    # par adresse IP, tous comptes confondus
        'code_connexion': '10/minute',        # saisie du code email de connexion, par adresse IP
        'code_connexion_renvoi': '5/minute',  # « renvoyer le code », par adresse IP
        # Par adresse IP. Au Burkina, tout un quartier ou une école peut partager la même :
        # ces limites arrêtent un robot, pas une classe qui s'inscrit.
        'inscription': '20/hour',         # comptes réellement créés
        'essais_inscription': '60/hour',  # toutes les demandes, même refusées
        'email': '20/hour',         # mot de passe oublié, renvoi du lien
        'emails_jour': '60/day',    # ces trois pages réunies (quota gratuit de Brevo : 300 par jour)
        'renouvellement': '120/hour',
        # Pour tout le site, toutes adresses confondues (config/limites.py, LimiteSite) : un
        # robot qui change d'adresse IP à chaque demande échappe aux limites ci-dessus.
        'inscriptions_site': config('LIMITE_INSCRIPTIONS_SITE', default='150/hour'),
        # Brevo gratuit : 300 emails par jour. Les liens « mot de passe oublié » ont leur part à
        # eux : une vague de fausses inscriptions ne peut pas empêcher un vrai client de rentrer.
        'emails_verification_site': config('LIMITE_EMAILS_VERIFICATION_SITE', default='220/day'),
        'emails_reinitialisation_site': config('LIMITE_EMAILS_REINITIALISATION_SITE', default='70/day'),
    },
    # X-Forwarded-For est réécrit ou supprimé par AdresseReelleMiddleware : il ne contient
    # jamais plus d'une adresse, la vraie.
    'NUM_PROXIES': 1,
}

SIMPLE_JWT = {
    'ACCESS_TOKEN_LIFETIME': timedelta(hours=1),
    'REFRESH_TOKEN_LIFETIME': timedelta(days=30),
    'ROTATE_REFRESH_TOKENS': True,
    # Laisser False tant que les applis n'enregistrent pas le jeton renouvelé : l'appli mobile garde
    # l'ancien, et chaque onglet du site a le sien. Refuser l'ancien les déconnecterait (FX-42, FX-43).
    'BLACKLIST_AFTER_ROTATION': False,
    # Ne pas activer CHECK_REVOKE_TOKEN tel quel (FX-44) : un jeton déjà émis n'a pas l'information
    # attendue, et le renouvellement recopie ce manque. L'accès répondrait 401 sans fin alors que
    # le renouvellement répond 200 : l'utilisateur resterait coincé sans être renvoyé à la connexion.
    'ALGORITHM': 'HS256',
    'AUTH_HEADER_TYPES': ('Bearer',),
}

# ── CORS ──────────────────────────────────────────────────────────────────────
CORS_ALLOW_ALL_ORIGINS = config('DEBUG', default=False, cast=bool)
CORS_ALLOWED_ORIGINS = config(
    'CORS_ALLOWED_ORIGINS',
    default='http://localhost:8000'
).split(',')

# ── SECURITE ──────────────────────────────────────────────────────────────────
X_FRAME_OPTIONS = 'DENY'
SECURE_BROWSER_XSS_FILTER = True
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = 'strict-origin-when-cross-origin'

# Adresse de l'administration. En ligne : un chemin secret (ADMIN_CHEMIN dans Render), pour que
# les robots qui essaient /admin/ sur tous les sites ne trouvent même pas la page de connexion.
# Ce n'est qu'une couche en plus : le verrou anti-force brute et le code email restent la vraie défense.
ADMIN_CHEMIN = config('ADMIN_CHEMIN', default='admin').strip().strip('/') + '/'
# Seuls l'administration et /gestion/ utilisent des sessions (les applis ont des jetons) :
# une session d'administrateur oubliée sur un PC partagé ne reste ouverte que 8 heures, pas 2 semaines.
SESSION_COOKIE_AGE = 8 * 3600

if not config('DEBUG', default=False, cast=bool):
    SECURE_SSL_REDIRECT = True
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = 31536000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
    SECURE_REDIRECT_EXEMPT = [r'^healthz/$']  # sonde de santé de l'hébergeur

# ── UPLOAD ────────────────────────────────────────────────────────────────────
DATA_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024
# Au-delà de 2,5 Mo, un fichier envoyé est écrit dans un fichier temporaire au lieu de
# rester en mémoire : plusieurs envois simultanés de 10 Mo saturaient les 512 Mo du serveur.
FILE_UPLOAD_MAX_MEMORY_SIZE = int(2.5 * 1024 * 1024)

# ── LOCALISATION ──────────────────────────────────────────────────────────────
LANGUAGE_CODE = 'fr-fr'
TIME_ZONE = 'Africa/Ouagadougou'
USE_I18N = True
USE_TZ = True

# ── FICHIERS ──────────────────────────────────────────────────────────────────
STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# ── API KEYS ──────────────────────────────────────────────────────────────────
GROQ_API_KEY = config('GROQ_API_KEY', default='')
GROQ_MODEL = config('GROQ_MODEL', default='openai/gpt-oss-120b')
# Les modèles gpt-oss « réfléchissent » avant d'écrire : 'low' fait apparaître la réponse
# bien plus vite. Mettre 'medium' ou 'high' pour des réponses plus poussées (plus lentes).
GROQ_REASONING_EFFORT = config('GROQ_REASONING_EFFORT', default='low')
# Reformulation de la question par l'IA avant la recherche : un appel IA de plus
# (1 à 3 s d'attente) et 3 recherches de plus. Désactivée par défaut.
RAG_EXPANSION = config('RAG_EXPANSION', default=False, cast=bool)

# ── LOGGING ───────────────────────────────────────────────────────────────────
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'handlers': {
        'console': {
            'class': 'logging.StreamHandler',
        },
    },
    'root': {
        'handlers': ['console'],
        'level': 'WARNING',
    },
    'loggers': {
        'django': {
            'handlers': ['console'],
            'level': 'INFO',
            'propagate': False,
        },
    },
}

# ── CACHE ─────────────────────────────────────────────────────────────────────
# Redis si REDIS_URL est défini (Docker : redis://redis:6379/1), sinon cache en base
# (hébergement gratuit sans Redis : table créée par `createcachetable`).
REDIS_URL = os.environ.get('REDIS_URL', 'redis://redis:6379/1' if os.environ.get('DB_HOST') == 'db' else '')
if REDIS_URL:
    CACHES = {
        'default': {
            'BACKEND': 'django_redis.cache.RedisCache',
            'LOCATION': REDIS_URL,
            'OPTIONS': {
                'CLIENT_CLASS': 'django_redis.client.DefaultClient',
            },
            'TIMEOUT': 3600,
        },
        # Verrous de connexion (authentification/antibruteforce.py) : préfixe à part.
        'securite': {
            'BACKEND': 'django_redis.cache.RedisCache',
            'LOCATION': REDIS_URL,
            'KEY_PREFIX': 'securite',
            'OPTIONS': {'CLIENT_CLASS': 'django_redis.client.DefaultClient'},
            'TIMEOUT': 3600,
        },
    }
else:
    CACHES = {
        'default': {
            # Cache en base de Django, avec des compteurs exacts (voir config/cache.py).
            'BACKEND': 'config.cache.CacheBaseCompteursExacts',
            'LOCATION': 'fasox_cache',
            'TIMEOUT': 3600,
            # 300 par défaut : au-delà, Django effaçait des verrous de sécurité encore valables.
            'OPTIONS': {'MAX_ENTRIES': 50000},
        },
        # Verrous de connexion à part (authentification/antibruteforce.py, securite()) : un robot
        # qui remplit le cache ordinaire, une adresse IP après l'autre, ne peut plus les faire effacer.
        'securite': {
            'BACKEND': 'config.cache.CacheBaseCompteursExacts',
            'LOCATION': 'fasox_cache_securite',
            'TIMEOUT': 3600,
            'OPTIONS': {'MAX_ENTRIES': 200000},
        },
    }
    # django-ratelimit préfère Redis/Memcached ; le cache en base convient pour une démo.
    SILENCED_SYSTEM_CHECKS = ['django_ratelimit.E003', 'django_ratelimit.W001']

# ── EMAILS (vérification d'adresse, mot de passe oublié) ─────────────────────
# En ligne : API HTTP de Brevo (le SMTP sortant est bloqué sur les services gratuits de Render).
# Sans BREVO_API_KEY : sur un PC, les emails s'affichent dans la console. Pas en ligne : le lien
# de réinitialisation serait lisible dans les journaux. L'envoi échoue alors, avec une erreur claire.
BREVO_API_KEY = config('BREVO_API_KEY', default='')
DEFAULT_FROM_EMAIL = config('DEFAULT_FROM_EMAIL', default='no-reply@fasox.local')
EMAIL_FROM_NAME = config('EMAIL_FROM_NAME', default='FasoX IA')
EMAIL_BACKEND = ('authentification.brevo.BrevoBackend' if BREVO_API_KEY or SUR_RENDER
                 else 'django.core.mail.backends.console.EmailBackend')
# Double authentification des utilisateurs : code par email à la connexion depuis un nouvel
# appareil (authentification/code_connexion.py). Plafond du site pour ces emails, par jour.
CODE_CONNEXION_ACTIF = config('CODE_CONNEXION_ACTIF', default=True, cast=bool)
CODE_CONNEXION_EMAILS_SITE_JOUR = config('CODE_CONNEXION_EMAILS_SITE_JOUR', default=150, cast=int)

# Lien « Ouvrir FasoX IA » des emails et des pages de confirmation.
FRONTEND_URL = config('FRONTEND_URL', default='https://develvis54.github.io/fasox-ia-web/')
# Durée de validité du lien de vérification (le lien de réinitialisation est limité à 1 h).
PASSWORD_RESET_TIMEOUT = 60 * 60 * 24 * 3
