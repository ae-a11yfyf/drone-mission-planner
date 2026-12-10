// Contenu des guides matériel & tutoriels, par onglet.
// Syntaxe des textes : `code` et **gras**. Blocs : p (paragraphe), ul (liste), code (copiable), note.
// Paramètres iNav vérifiés dans settings.yaml (unités : cm, cm/s) ; MSP Override vérifié dans le
// code source Betaflight (rx/msp_override.c, cli/settings.c, msp/msp_box.c).

export const GUIDES = {
  multirotor: {
    label: 'Drone GPS — iNav',
    intro: "Drone Mission Planner envoie des missions **iNav** (protocole MSP). Betaflight ne sait pas voler de façon autonome par waypoints : un flashage iNav est nécessaire.",
    steps: [
      {
        title: 'Matériel requis',
        blocks: [
          { ul: [
            "Carte de vol prise en charge par iNav (F405, F722, H743…) : vérifiez que **votre cible exacte** figure dans la liste du flasheur iNav.",
            "Module GPS **avec magnétomètre** (ex. M10Q-5883, BN-880) : le compas est fortement recommandé en multirotor (sans lui, le cap n'est connu qu'en mouvement).",
            "**Baromètre** (souvent intégré à la FC) : indispensable au maintien d'altitude.",
            "Radiocommande avec un interrupteur **3 positions** libre (+ un interrupteur pour le RTH).",
          ] },
        ],
      },
      {
        title: 'Sauvegarder Betaflight, puis flasher iNav',
        blocks: [
          { p: "Dans Betaflight Configurator, onglet CLI, tapez la commande suivante puis enregistrez le texte affiché : c'est votre sauvegarde." },
          { code: 'diff all', caption: 'CLI Betaflight' },
          { ul: [
            "Installez **INAV Configurator**, onglet *Firmware Flasher* : choisissez la cible correspondant à la carte, cochez *Full chip erase*, flashez.",
            "Refaites la configuration de base (assistant, récepteur, moteurs) : une configuration Betaflight **ne s'importe pas** dans iNav.",
          ] },
        ],
      },
      {
        title: 'Paramétrage dans INAV Configurator',
        blocks: [
          { ul: [
            "*Ports* : activez **GPS** sur l'UART où le module est branché (le compas est en I2C).",
            "*Configuration* : GPS activé (protocole **UBLOX**), magnétomètre et baromètre activés. Calibrez l'accéléromètre (6 positions) et le compas.",
            "*Modes* : interrupteur 3 positions → position 1 **ANGLE** (ou ACRO), position 2 **NAV POSHOLD**, position 3 **NAV WP** (lance la mission). Ajoutez **NAV RTH** sur un autre interrupteur.",
          ] },
          { p: 'Réglages de navigation (CLI iNav) :' },
          { code: 'set nav_wp_radius = 300\nset nav_auto_speed = 500\nset nav_max_auto_speed = 1000\nset nav_mc_bank_angle = 30\nsave',
            caption: 'CLI iNav' },
          { ul: [
            "`nav_wp_radius` en **cm** (300 = point validé à 3 m ; 300 à 500 conseillé) ; vitesses en **cm/s** (500 = 5 m/s) ; inclinaison max en degrés.",
            "Le paramètre `nav_mc_vel_xy_max` parfois cité **n'existe pas** dans iNav : la vitesse se règle avec `nav_auto_speed` / `nav_max_auto_speed`.",
            "Altitudes : Drone Mission Planner envoie par défaut des altitudes **relatives au point de départ (Home = 0 m)** — réglage *Altitudes iNav* de la carte 4. Le mode AMSL exige iNav 6 ou plus.",
          ] },
        ],
      },
      {
        title: 'Utilisation & sécurité',
        blocks: [
          { ul: [
            "Tracez la mission, puis lisez les alertes (relief, batterie, **point 1 à moins de 100 m du départ**).",
            "Branchez la FC en USB, carte 5 → **Connecter** → **Envoyer la mission** (relue point par point puis sauvegardée). Ou bien *Exporter → .mission* et ouvrez le fichier dans INAV Configurator (*Mission Control*) pour contrôle.",
            "Débranchez l'USB, attendez le **fix GPS 3D** (au moins 6 satellites) : le Home est enregistré à l'armement.",
            "Décollez en ANGLE, montez à hauteur de sécurité, basculez sur **NAV WP**.",
          ] },
          { note: "Gardez le doigt sur l'interrupteur pendant tout le vol : repasser en ANGLE reprend la main immédiatement.", level: 'warn' },
        ],
      },
    ],
  },

  fixedwing: {
    label: 'Aile volante — iNav',
    intro: "Les missions d'aile volante utilisent aussi **iNav**. Le rayon et le sens d'orbite sont des réglages **globaux** de la FC (non portés par les waypoints).",
    steps: [
      {
        title: 'Matériel requis',
        blocks: [
          { ul: [
            "Carte de vol « wing » compatible iNav (ex. SpeedyBee F405 Wing, Matek F405-WING/WMN) avec servos d'élevons et ESC.",
            "**GPS indispensable** ; compas **facultatif** sur aile (le cap est déduit de la trajectoire GPS).",
            "**Tube de Pitot** (vitesse air) : recommandé, facultatif. Baromètre recommandé.",
          ] },
        ],
      },
      {
        title: 'Flasher et configurer iNav',
        blocks: [
          { ul: [
            "Flashez iNav (cible de la carte). Dans l'assistant, choisissez la plateforme **Airplane** et le mixage **Flying Wing**.",
            "Vérifiez le sens de chaque gouverne (onglets *Mixer* / *Outputs*), puis calibrez l'accéléromètre sur **6 positions**, aile à plat pour le niveau.",
          ] },
          { p: 'Paramètres critiques (CLI iNav) :' },
          { code: 'set nav_fw_cruise_thr = 1400\nset nav_fw_bank_angle = 35\nset nav_fw_loiter_radius = 5000\nset fw_loiter_direction = RIGHT\nsave',
            caption: 'CLI iNav' },
          { ul: [
            "`nav_fw_cruise_thr` est un **gaz** de croisière (µs, 1000 à 2000), pas une vitesse : assez haut pour ne pas décrocher.",
            "`nav_fw_loiter_radius` est en **cm** : 4000 à 5000 = 40 à 50 m. `fw_loiter_direction` : RIGHT (horaire) ou LEFT.",
            "Reportez la même inclinaison (bank) dans Drone Mission Planner (carte 1b) : le lissage des virages sur la carte en dépend. Drone Mission Planner peut écrire rayon et sens lui-même (case *Écrire aussi rayon/sens d'orbite dans la FC*).",
            "*Modes* : **ANGLE**, **NAV WP**, **NAV RTH** et, pour un lancer main, **NAV LAUNCH**.",
            "La fin de mission se choisit dans Drone Mission Planner (carte 4) : RTH, orbite infinie au dernier point, ou atterrissage (exige l'autoland iNav 7 configuré).",
          ] },
        ],
      },
      {
        title: 'Procédure de lancement',
        blocks: [
          { ul: [
            "Envoyez la mission : Drone Mission Planner bloque si la vitesse est sous **1,3 × la vitesse de décrochage**, et signale pentes et virages trop serrés.",
            "Attendez le fix GPS 3D. Lancez en **ANGLE** (ou **NAV LAUNCH**), montez à altitude de sécurité, puis basculez sur **NAV WP**.",
          ] },
          { note: "Repasser en ANGLE reprend la main à tout moment ; gardez NAV RTH accessible.", level: 'warn' },
        ],
      },
    ],
  },

  indoor: {
    label: 'Drone sans GPS — Betaflight',
    intro: "Le séquenceur fonctionne sous **Betaflight**, sans GPS ni iNav. Drone Mission Planner envoie des positions de manches simulées (`MSP_SET_RAW_RC`, 50 fois par seconde) : la position du drone est **estimée**, jamais mesurée.",
    steps: [
      {
        title: 'Principe & matériel',
        blocks: [
          { ul: [
            "Micro-drone sous Betaflight (ex. tiny whoop type Air65) et une **radiocommande appairée** : elle reste votre interrupteur de reprise en main.",
            "Liaison PC ↔ FC pendant le vol : **USB** pour les essais sans hélices (drone attaché au câble), ou une liaison sans fil qui apparaît comme un **port COM** côté PC et arrive sur un UART de la FC configuré en MSP (pont série Bluetooth / Wi-Fi). Les solutions via ExpressLRS sont à valider avec votre matériel.",
            "Fermez Betaflight Configurator avant d'utiliser Drone Mission Planner : un port COM ne se partage pas.",
          ] },
        ],
      },
      {
        title: 'Firmware avec MSP Override',
        blocks: [
          { note: "`feature MSP_OVERRIDE` n'existe pas dans Betaflight (la commande serait refusée) : MSP Override est une **option de compilation** du firmware.", level: 'warn' },
          { p: 'Vérifiez sa présence dans le CLI Betaflight :' },
          { code: 'get msp_override', caption: 'CLI Betaflight' },
          { p: "Si `msp_override_channels_mask` apparaît, l'option est présente. Sinon, reflashez un firmware compilé avec l'option **MSP Override** (`USE_RX_MSP_OVERRIDE`, build personnalisé)." },
        ],
      },
      {
        title: 'Paramétrage Betaflight (CLI + Modes)',
        blocks: [
          { code: 'set msp_override_channels_mask = 31\nset msp_override_failsafe = OFF\nsave', caption: 'CLI Betaflight' },
          { ul: [
            "Le masque additionne les voies prises par le PC, dans l'ordre AETR : **1** Roll, **2** Pitch, **4** Gaz, **8** Lacet, **16** AUX1, **32** AUX2. **31** = les 4 manches + AUX1 (armement par Drone Mission Planner).",
            "Attention : **47** (= 32 + 15) donne les 4 manches **+ AUX2**, pas AUX1. Avec les réglages par défaut de Drone Mission Planner (armement sur AUX1), utilisez **31**.",
            "`msp_override_failsafe = OFF` : la liaison radio reste obligatoire ; si elle est perdue, le failsafe Betaflight s'applique.",
            "*Modes* : **ARM** sur AUX1 (plage incluant 1900 µs) ; **ANGLE** sur AUX2, maintenu actif **par la radio** ; **MSP OVERRIDE** sur un interrupteur dédié, par ex. AUX3 (hors du masque).",
          ] },
          { note: "Reprise en main : laissez l'interrupteur ARM de la radio sur OFF. Couper l'interrupteur MSP OVERRIDE rend toutes les voies à la radio → **désarmement immédiat**, même si le PC plante.", level: 'ok' },
        ],
      },
      {
        title: 'Calibrage & utilisation pas à pas',
        blocks: [
          { ul: [
            "**Sans hélices** : *Simulation à blanc* pour vérifier trajectoire, durées et plafond.",
            "**Sans hélices, vol réel** : MSP OVERRIDE et ANGLE actifs sur la radio, cochez la confirmation, lancez. Les moteurs doivent armer, tourner puis s'arrêter. Testez la barre **Espace** et l'interrupteur MSP OVERRIDE.",
            "**Avec hélices**, pièce dégagée : Décollage **0,8 m** → Stationnaire 5 s → Atterrissage. Le drone monte : baissez le *Gaz de stationnaire* ; il s'enfonce : augmentez-le.",
            "**Compensation batterie** : négative avec une LiPo pleine (4,35 V), positive à mi-vol (3,8 V).",
            "**Vitesse horizontale** : programmez « Avancer 2 m », mesurez la distance réelle, puis coefficient × (distance réelle ÷ 2).",
            "**Rotation** : programmez 90°, mesurez l'angle réel, ajustez *Lacet plein manche* dans le même rapport.",
          ] },
          { note: "Le vol est en boucle ouverte : les distances dérivent. Hélices protégées, personne à proximité, radio en main.", level: 'warn' },
        ],
      },
    ],
  },
};
