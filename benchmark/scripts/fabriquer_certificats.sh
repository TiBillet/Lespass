#!/usr/bin/env bash
# Fabrique l'autorite de certification locale du banc et le certificat des domaines du banc.
# / Builds the bench's local certificate authority and the certificate of the bench domains.
#
# LOCALISATION : benchmark/scripts/fabriquer_certificats.sh
#
# POURQUOI : la pile du banc tourne en DEBUG=0, comme la production. Les cookies de session
# sont alors « Secure » : le generateur doit parler en HTTPS. Et Lespass verifie le certificat
# de l'ancien Fedow quand DEBUG=0. Il faut donc de vrais certificats, signes par une autorite
# que les conteneurs reconnaissent (REQUESTS_CA_BUNDLE, voir benchmark/scripts/start_banc_django.sh).
# Voir TECH_DOC/SESSIONS/CHARGE/SPEC.md §5.3.
# / The bench runs with DEBUG=0: secure cookies need HTTPS, and Lespass checks Fedow's certificate.
#
# Les fichiers vont dans benchmark/certs/ (ignore par git). Ce sont des cles du banc
# seulement : elles ne servent a rien ailleurs. Relancable : ne refait rien si tout existe.
# / Files go to benchmark/certs/ (git-ignored). Bench-only keys. Idempotent.

set -euo pipefail

DOSSIER_DU_BANC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DOSSIER_DES_CERTIFICATS="$DOSSIER_DU_BANC/certs"
DOMAINE_DU_BANC="${DOMAINE_DU_BANC:-tibillet.banc}"

mkdir -p "$DOSSIER_DES_CERTIFICATS"
cd "$DOSSIER_DES_CERTIFICATS"

if [ -f autorite.pem ] && [ -f domaines.pem ] && [ -f domaines.key ]; then
    echo "Certificats du banc deja presents dans $DOSSIER_DES_CERTIFICATS"
    exit 0
fi

# 1. L'autorite de certification du banc (10 ans). Les extensions « critical » sont
#    exigees par Python 3.13 (verification X509 stricte, image Locust) : sans elles,
#    « CA cert does not include key usage extension ».
# / 1. The bench's certificate authority (10 years). Critical extensions are required by
#   Python 3.13's strict X509 check.
openssl req -x509 -newkey rsa:2048 -nodes -days 3650 \
    -keyout autorite.key -out autorite.pem \
    -subj "/CN=Autorite du banc de charge TiBillet" \
    -addext "basicConstraints=critical,CA:TRUE" \
    -addext "keyUsage=critical,keyCertSign,cRLSign" \
    -addext "subjectKeyIdentifier=hash" 2> /dev/null

# 2. Le certificat des domaines : le domaine du banc et tous ses sous-domaines
#    (lieux, fedow.<domaine>). Un joker ne couvre qu'un seul niveau de sous-domaine.
# / 2. The domains certificate: the bench domain and all its subdomains.
cat > domaines.cnf <<EOF
[req]
distinguished_name = dn
prompt = no
[dn]
CN = $DOMAINE_DU_BANC
[ext]
subjectAltName = DNS:$DOMAINE_DU_BANC, DNS:*.$DOMAINE_DU_BANC
basicConstraints = critical, CA:FALSE
keyUsage = critical, digitalSignature, keyEncipherment
extendedKeyUsage = serverAuth
subjectKeyIdentifier = hash
authorityKeyIdentifier = keyid, issuer
EOF

openssl req -newkey rsa:2048 -nodes -keyout domaines.key -out domaines.csr \
    -config domaines.cnf 2> /dev/null
openssl x509 -req -in domaines.csr -CA autorite.pem -CAkey autorite.key -CAcreateserial \
    -out domaines.pem -days 3650 -extfile domaines.cnf -extensions ext 2> /dev/null

# Lisible par les conteneurs (utilisateurs tibillet, fedow, nginx).
# / Readable by the containers.
chmod 644 autorite.pem domaines.pem domaines.key

echo "Certificats du banc fabriques dans $DOSSIER_DES_CERTIFICATS (domaine : $DOMAINE_DU_BANC)"
