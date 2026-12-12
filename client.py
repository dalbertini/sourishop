#!/usr/bin/env python3
# SourisHop - client : le PC controle. Il ecoute sur le port et rejoue
# la souris et le clavier envoyes par le serveur.
# Sortie de secours : ramener la souris au bord GAUCHE de cet ecran, ou F12.
import configparser
import ctypes
import json
import os
import socket
import threading

from pynput import mouse, keyboard

BORD = 4


class Client:
    def __init__(self):
        cfg = configparser.ConfigParser()
        cfg.read("config.ini", encoding="utf-8")
        self.port = cfg.getint("common", "port", fallback=51234)

        user32 = ctypes.windll.user32
        self.cw = user32.GetSystemMetrics(0)
        self.ch = user32.GetSystemMetrics(1)

        self.controle = False     # True = le serveur nous pilote
        self.injectant = False    # True quand on rejoue un evenement nous-memes
        self.sock_conn = None
        self.verrou = threading.Lock()
        self.souris = mouse.Controller()
        self.clavier = keyboard.Controller()
        self.listeners = []
        print(f"SourisHop client v8, ecran {self.cw}x{self.ch}, port {self.port}")
        print("F12 ou bord gauche pour rendre la main. F9 pour arreter le client.")

    # ---------- evenements locaux (echap) ----------

    def echapper(self):
        """Le client demande la main : on previent le serveur."""
        with self.verrou:
            if not self.controle:
                return
            self.controle = False
        # arret des listeners dans un thread separe : pynput se bloque si on
        # stoppe un listener depuis son propre callback (cas du F12)
        threading.Thread(target=self.arreter_listeners).start()
        self.envoyer({"t": "back"})
        print("<- main rendue au serveur")

    def souris_locale(self, x, y, *reste):
        # le bord gauche rend la main, que l'evenement soit rejoue ou physique
        if self.controle and not self.injectant and x <= BORD:
            self.echapper()

    def touche_locale(self, cle, *reste):
        # F9 = arret du client, fiable depuis les deux claviers
        # (un Ctrl+C rejoue n'est pas honore par les consoles Windows)
        if self.controle and cle == keyboard.Key.f9:
            print("F9 : arret du client.")
            os._exit(0)
        # F12 rend la main, meme quand il vient du clavier du serveur (rejoue)
        if self.controle and cle == keyboard.Key.f12:
            self.echapper()
            return False  # F12 intercepte : ni console ni appli ne le voit

    # ---------- rejouer les evenements du serveur ----------

    def rejouer(self, msg):
        t = msg.get("t")
        if t == "mv":
            x, y = self.souris.position
            nx, ny = max(0, min(self.cw - 1, x + msg["dx"])), max(0, min(self.ch - 1, y + msg["dy"]))
            self.injectant = True
            self.souris.position = (nx, ny)
            self.injectant = False
        elif t == "cl":
            bouton = mouse.Button[msg["b"]]
            self.injectant = True
            self.souris.press(bouton) if msg["p"] else self.souris.release(bouton)
            self.injectant = False
        elif t == "sc":
            self.injectant = True
            self.souris.scroll(msg["dx"], msg["dy"])
            self.injectant = False
        elif t == "k":
            cle = self.decode_cle(msg["k"])
            if cle is None:
                return
            self.injectant = True
            self.clavier.press(cle) if msg["s"] == "p" else self.clavier.release(cle)
            self.injectant = False
        elif t == "go":
            with self.verrou:
                if not self.controle:
                    self.controle = True
                    self.demarrer_listeners()
            print("-> controle recu du serveur")
        elif t == "stop":
            with self.verrou:
                self.controle = False
                self.arreter_listeners()

    @staticmethod
    def decode_cle(txt):
        genre, valeur = txt.split(":", 1)
        if genre == "c":
            return keyboard.KeyCode.from_char(valeur)
        try:
            return keyboard.Key[valeur]
        except KeyError:
            return None

    def demarrer_listeners(self):
        self.listeners = [
            mouse.Listener(on_move=self.souris_locale),
            # suppress=False : le clavier du client reste utilisable en permanence
            # (Ctrl+C dans sa console marche meme pendant le partage)
            keyboard.Listener(on_press=self.touche_locale, suppress=False),
        ]
        for l in self.listeners:
            l.start()

    def arreter_listeners(self):
        for l in self.listeners:
            l.stop()
        self.listeners = []

    # ---------- reseau ----------

    def envoyer(self, obj):
        if self.sock_conn is not None:
            try:
                self.sock_conn.sendall((json.dumps(obj) + "\n").encode("utf-8"))
            except OSError:
                pass

    def servir(self):
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("0.0.0.0", self.port))
        srv.listen(1)
        srv.settimeout(0.5)  # sans cela, Ctrl+C ne peut pas interrompre accept()
        print("En attente du serveur...")
        while True:
            try:
                conn, addr = srv.accept()
            except socket.timeout:
                continue
            conn.settimeout(0.5)  # idem pour recv : Ctrl+C repond en moins de 0,5 s
            print(f"Serveur connecte : {addr[0]}")
            self.sock_conn = conn
            self.envoyer({"t": "hello", "w": self.cw, "h": self.ch})
            tampon = b""
            try:
                while True:
                    try:
                        data = conn.recv(4096)
                    except socket.timeout:
                        continue
                    if not data:
                        break
                    tampon += data
                    while b"\n" in tampon:
                        ligne, tampon = tampon.split(b"\n", 1)
                        self.rejouer(json.loads(ligne.decode("utf-8")))
            except OSError:
                pass
            print("Serveur deconnecte.")
            self.sock_conn = None
            with self.verrou:
                self.controle = False
                self.arreter_listeners()

def main():
    client = Client()
    try:
        client.servir()
    except KeyboardInterrupt:
        with client.verrou:
            client.controle = False
            client.arreter_listeners()
        if client.sock_conn is not None:
            try:
                client.sock_conn.close()
            except OSError:
                pass
        print("\nSourisHop client arrete.")


if __name__ == "__main__":
    main()
