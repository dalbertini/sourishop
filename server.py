#!/usr/bin/env python3
# SourisHop - serveur : le PC qui possede la souris et le clavier.
# Quand le curseur touche le bord droit de l'ecran, le controle passe au PC client.
import configparser
import ctypes
import json
import os
import queue
import socket
import sys
import threading
import time

from pynput import mouse, keyboard

BORD = 4  # largeur en px de la "zone de bord"
VERSION = "v8"

def securiser(fonction):
    """Enveloppe un callback pynput : aucune exception ne tue le listener en silence."""
    def interne(*args, **kwargs):
        try:
            return fonction(*args, **kwargs)
        except Exception as e:  # on affiche mais on laisse le listener vivre
            print(f"!! erreur dans {fonction.__name__} : {e!r}")
    return interne


class Serveur:
    def __init__(self):
        cfg = configparser.ConfigParser()
        cfg.read("config.ini", encoding="utf-8")
        self.ip_client = cfg.get("server", "client_ip", fallback="192.168.1.50")
        self.port = cfg.getint("common", "port", fallback=51234)

        user32 = ctypes.windll.user32
        self.sw = user32.GetSystemMetrics(0)   # largeur ecran local
        self.sh = user32.GetSystemMetrics(1)

        self.partage = False          # True = on controle le PC client
        self.sock = None
        self.verrou = threading.Lock()
        self.dernier = None           # reference pour les deltas souris
        self.cw = self.ch = None      # taille de l'ecran du client
        self.clavier_actif = None     # listener clavier courant
        self.dernier_ctrl = None       # horodatage du dernier Ctrl (double-Ctrl = retour)

        # point fixe ou le curseur reste epingle pendant le partage
        self.ancre = (self.sw - BORD - 2, self.sh // 2)

        # file des deplacements de curseur : pynput interdit de bouger la souris
        # depuis l'interieur d'un callback de listener (crochet bas niveau),
        # donc un thread dedie applique les positions.
        self.file_positions = queue.Queue()

        self.souris = mouse.Controller()
        self.clavier = keyboard.Controller()
        print(f"SourisHop serveur {VERSION} -> {self.ip_client}:{self.port}")
        print(f"Ecran local : {self.sw}x{self.sh}. Ctrl+C pour quitter.")

    # ---------- thread dedie aux deplacements de curseur ----------

    def deplacer(self, pos, maj_dernier=False):
        """Demande un deplacement du curseur (jamais depuis un callback)."""
        self.file_positions.put((pos, maj_dernier))

    def travailleur_positions(self):
        while True:
            pos, maj = self.file_positions.get()
            try:
                self.souris.position = pos
                if maj:
                    self.dernier = pos
            except Exception as e:
                print(f"!! deplacement curseur : {e!r}")

    # ---------- reseau ----------

    def envoyer(self, obj):
        with self.verrou:
            if self.sock is None:
                return
            try:
                self.sock.sendall((json.dumps(obj) + "\n").encode("utf-8"))
            except OSError:
                self.sock = None
                self.quitter_partage()

    def recevoir(self):
        """Thread de reception : hello (taille client) et back (retour de main)."""
        tampon = b""
        while True:
            if self.sock is None:
                return
            try:
                data = self.sock.recv(4096)
            except OSError:
                self.sock = None
                self.quitter_partage()
                return
            if not data:
                self.sock = None
                self.quitter_partage()
                return
            tampon += data
            while b"\n" in tampon:
                ligne, tampon = tampon.split(b"\n", 1)
                self.traiter(json.loads(ligne.decode("utf-8")))

    def traiter(self, msg):
        t = msg.get("t")
        if t == "hello":
            self.cw, self.ch = msg["w"], msg["h"]
            print(f"Client connecte, ecran {self.cw}x{self.ch}")
        elif t == "back":
            self.quitter_partage()

    def connecter(self):
        while self.sock is None:
            try:
                s = socket.create_connection((self.ip_client, self.port), timeout=3)
            except OSError:
                print("Client introuvable, nouvel essai dans 3 s...")
                threading.Event().wait(3)
                continue
            s.settimeout(None)  # le timeout de 3 s etait pour la connexion seulement
            self.sock = s
            threading.Thread(target=self.recevoir, daemon=True).start()
            print("Connexion etablie avec le client.")

    # ---------- partage ----------

    def entrer_partage(self, y):
        if self.sock is None:
            print("!! impossible d'entrer en partage : client non connecte")
            return
        self.partage = True
        ctypes.windll.user32.SetCursorPos(self.ancre[0], self.ancre[1])
        self.ecouter_clavier(suppress=True)         # les touches partent chez le client
        self.envoyer({"t": "go"})
        print("-> controle du client")

    def quitter_partage(self):
        if not self.partage:
            return
        self.partage = False
        self.envoyer({"t": "stop"})
        self.ecouter_clavier(suppress=False)
        # curseur un peu a l'interieur de l'ecran pour ne pas re-declencher le bord
        ctypes.windll.user32.SetCursorPos(self.sw - BORD - 12, self.sh // 2)
        print("<- retour sur le serveur")

    def ecouter_clavier(self, suppress):
        # dans un thread separe : pynput se bloque si on stoppe un listener
        # depuis son propre callback (F12/double-Ctrl)
        threading.Thread(target=self._swap_clavier, args=(suppress,)).start()

    def _swap_clavier(self, suppress):
        if self.clavier_actif is not None:
            self.clavier_actif.stop()
        self.clavier_actif = keyboard.Listener(
            on_press=securiser(self.touche_presse),
            on_release=securiser(self.touche_relachee),
            suppress=suppress)
        self.clavier_actif.start()

    # ---------- evenements locaux ----------
    # NB : pynput passe un argument final 'injected' (True si l'evenement
    # vient d'un programme, pas du materiel). On le capte via *reste.

    def souris_move(self, x, y, *reste):
        injecte = bool(reste) and reste[0]
        if injecte:
            return  # nos propres deplacements ne comptent pas comme mouvement
        if self.partage:
            # mode relatif : delta par rapport a l'ancre, puis recentrage
            # immediat du curseur via SetCursorPos (l'API Windows directement,
            # jamais via pynput Controller qui est interdit dans un callback)
            dx, dy = x - self.ancre[0], y - self.ancre[1]
            ctypes.windll.user32.SetCursorPos(self.ancre[0], self.ancre[1])
            if dx or dy:
                kx = self.cw / self.sw if self.cw else 1.0
                ky = self.ch / self.sh if self.ch else 1.0
                self.envoyer({"t": "mv", "dx": round(dx * kx), "dy": round(dy * ky)})
        else:
            # declenchement : bord droit atteint en allant vers la droite
            if (x >= self.sw - 1 and self.dernier is not None
                    and x > self.dernier[0]):
                self.connecter_si_besoin()
                self.entrer_partage(y)
            self.dernier = (x, y)

    def connecter_si_besoin(self):
        if self.sock is None:
            print("Pas de connexion, tentative...")
            try:
                s = socket.create_connection((self.ip_client, self.port), timeout=1)
                s.settimeout(None)  # idem : sans cela, recv() echoue au bout d'1 s
                self.sock = s
                threading.Thread(target=self.recevoir, daemon=True).start()
            except OSError:
                pass

    def souris_click(self, x, y, button, pressed, *reste):
        if self.partage:
            self.envoyer({"t": "cl", "b": button.name, "p": pressed})

    def souris_scroll(self, x, y, dx, dy, *reste):
        if self.partage:
            self.envoyer({"t": "sc", "dx": dx, "dy": dy})

    def touche_presse(self, cle, *reste):
        # F9 = arret du serveur, fiable y compris pendant le partage
        if cle == keyboard.Key.f9:
            print("F9 : arret du serveur.")
            os._exit(0)
        if not self.partage:
            return
        if cle in (keyboard.Key.ctrl_l, keyboard.Key.ctrl, keyboard.Key.ctrl_r):
            maintenant = time.monotonic()
            if (self.dernier_ctrl is not None
                    and maintenant - self.dernier_ctrl < 0.45):
                self.dernier_ctrl = None
                print("(ctrl x2)")
                self.quitter_partage()   # double-Ctrl : retour maison, reseau ou pas
                return
            self.dernier_ctrl = maintenant
            print("(ctrl...)")   # repere : le mecanisme a vu le premier Ctrl
        self.envoyer({"t": "k", "k": self.cle_txt(cle), "s": "p"})

    def touche_relachee(self, cle, *reste):
        if self.partage:
            self.envoyer({"t": "k", "k": self.cle_txt(cle), "s": "r"})

    @staticmethod
    def cle_txt(cle):
        try:
            return "c:" + cle.char
        except AttributeError:
            return "n:" + (cle.name or "?")

def main():
    srv = Serveur()
    threading.Thread(target=srv.travailleur_positions, daemon=True).start()
    with mouse.Listener(on_move=securiser(srv.souris_move),
                        on_click=securiser(srv.souris_click),
                        on_scroll=securiser(srv.souris_scroll)):
        srv.connecter()
        srv.ecouter_clavier(suppress=False)
        try:
            while True:
                threading.Event().wait(1)
        except KeyboardInterrupt:
            print(f"\nSourisHop serveur {VERSION} arrete.")


if __name__ == "__main__":
    sys.exit(main())
