# SourisHop 🖱️

# ⚠️ CE PROJET NE MARCHE PAS — EN PAUSE ⚠️

> **Ce projet n'est pas fonctionnel et n'est plus maintenu.**
> La connexion TCP, le clavier distant et les clics fonctionnent, mais le partage du curseur n'a jamais pu être stabilisé (curseurs en parallèle ou mouvements chaotiques). Pour un usage réel, tournez-vous vers [Deskflow](https://github.com/deskflow/deskflow).

Le code est conservé à titre d'expérimentation personnelle.

---

Partagez **une seule souris et un seul clavier** entre deux PC Windows reliés en réseau filaire. Quand le curseur touche le bord droit de l'écran, il saute sur l'écran de l'autre PC. Ramenez-le au bord gauche (ou appuyez sur `F12`) pour reprendre la main.

Le KVM logiciel minimaliste : zéro grille d'écrans, zéro TLS, zéro "screen name". Une IP dans `config.ini`, et c'est tout.

## Principe

```
┌─────────────────────┐          TCP (LAN)          ┌─────────────────────┐
│  PC A — serveur     │ ──────────────────────────► │  PC B — client      │
│  souris + clavier   │   évènements souris/clavier │  rejoue les entrées  │
│  physiques          │                             │                     │
└─────────────────────┘                             └─────────────────────┘
   bord droit = je passe chez B             bord gauche ou F12 = je rends la main
```

- `server.py` : à lancer sur le PC qui possède la souris et le clavier. Il intercepte les évènements au bord droit de l'écran et les envoie en JSON sur TCP.
- `client.py` : à lancer sur le PC contrôlé. Il écoute, rejoue les mouvements, clics, molette et touches, et rend la main quand sa souris touche son bord gauche.
- Protocole : lignes JSON sur TCP (port 51234 par défaut). TCP plutôt qu'UDP : pas un clic perdu, et aucun conflit avec les ports UDP de Landrop.

## Installation (sur les deux PC)

```bash
pip install pynput
```

## Configuration

Éditez `config.ini` **sur le PC serveur uniquement** :

```ini
[common]
port = 51234

[server]
client_ip = 192.168.1.50   ; l'IP du PC client
```

## Pare-feu (une fois, en administrateur, sur le PC client)

```powershell
netsh advfirewall firewall add rule name="SourisHop" dir=in action=allow protocol=TCP localport=51234
```

## Lancement

```bash
# PC B (contrôlé)   :
python client.py

# PC A (souris/clavier) :
python server.py
```
Poussez la souris contre le bord droit de l'écran du PC A : le contrôle passe au PC B.

## Sorties de secours

| Action | Effet |
|---|---|
| Souris au bord **gauche** de l'écran du PC contrôlé | la main revient au serveur |
| Touche `F12` sur le PC contrôlé | la main revient au serveur |
| `Ctrl+C` dans les consoles | arrêt propre |

## Limites connues (v1)

- Les touches frappées pendant le partage ne tapent pas dans les fenêtres Windows élevées (UAC, écran de login admin).
- Pas de partage du presse-papiers (prévu en v2).
- Le serveur gère un seul client.

## Licence

MIT
