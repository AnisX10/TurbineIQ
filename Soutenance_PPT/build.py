from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION
BG=RGBColor(0x0B,0x12,0x20);PAN=RGBColor(0x15,0x20,0x30);W=RGBColor(0xE6,0xEB,0xF0)
MU=RGBColor(0x9A,0xA7,0xB6);CY=RGBColor(0x2B,0xD4,0xF5);OR=RGBColor(0xF2,0x8C,0x28)
p=Presentation();p.slide_width=Inches(13.333);p.slide_height=Inches(7.5)
H,B="Bahnschrift","Segoe UI"
def tx(s,x,y,w,h,t,sz=16,c=W,f=B,bold=False,al=None):
    tb=s.shapes.add_textbox(Inches(x),Inches(y),Inches(w),Inches(h));tf=tb.text_frame;tf.word_wrap=True
    for i,l in enumerate(t.split("\n")):
        pa=tf.paragraphs[0] if i==0 else tf.add_paragraph();r=pa.add_run();r.text=l
        r.font.size=Pt(sz);r.font.color.rgb=c;r.font.name=f;r.font.bold=bold;pa.space_after=Pt(6)
        if al:pa.alignment=al
    return tb
def box(s,x,y,w,h,c=PAN,line=None):
    r=s.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE,Inches(x),Inches(y),Inches(w),Inches(h))
    r.adjustments[0]=0.06;r.fill.solid();r.fill.fore_color.rgb=c
    if line:r.line.color.rgb=line;r.line.width=Pt(1.2)
    else:r.line.fill.background()
    return r
n=[0]
def slide(kick,title,notes):
    s=p.slides.add_slide(p.slide_layouts[6]);s.background.fill.solid();s.background.fill.fore_color.rgb=BG
    n[0]+=1
    if kick:
        tx(s,0.6,0.35,10,0.4,f"{n[0]:02d} — {kick}",12,CY,H,True)
        tx(s,0.6,0.7,12,0.9,title,32,W,H,True)
        tx(s,0.6,7.0,9,0.3,"Ferroudj Tedjeddine · M2 Commande Automatique · UMBB",10,MU)
        tx(s,12.2,7.0,0.6,0.3,str(n[0]),10,MU,al=PP_ALIGN.RIGHT)
    s.notes_slide.notes_text_frame.text=notes
    return s
def cards(s,items,y=1.9,h=4.6,col=None):
    k=len(items);w=(12.1-0.3*(k-1))/k
    for i,(t,b) in enumerate(items):
        x=0.6+i*(w+0.3);box(s,x,y,w,h,line=col)
        tx(s,x+0.2,y+0.2,w-0.4,0.6,t,17,CY,H,True);tx(s,x+0.2,y+0.9,w-0.4,h-1,b,14,W)
def src(s,t): tx(s,0.6,6.6,12,0.4,"Sources : "+t,10,MU)

# 1 cover
s=slide(None,None,"Bonjour. Je présente la conception d'un système intelligent de maintenance prédictive pour un moteur asynchrone, combinant instrumentation industrielle, IoT et apprentissage automatique. (≈30 s)")
s.shapes.add_picture("m2.jpg",Inches(5.2),0,height=Inches(7.5))
g=s.shapes.add_shape(MSO_SHAPE.RECTANGLE,0,0,Inches(6.2),Inches(7.5));g.fill.solid();g.fill.fore_color.rgb=BG;g.line.fill.background()
tx(s,0.6,0.8,5.4,0.4,"SOUTENANCE — MASTER 2 COMMANDE AUTOMATIQUE",12,CY,H,True)
tx(s,0.6,1.4,5.4,3.6,"Conception d'un système intelligent de maintenance prédictive d'un moteur asynchrone",30,W,H,True)
tx(s,0.6,4.5,5.4,1,"basé sur l'instrumentation industrielle, l'IoT et le Machine Learning",17,OR)
tx(s,0.6,5.8,5.4,1,"Ferroudj Tedjeddine\nUniversité M'Hamed Bougara de Boumerdès — Algérie",14,MU)

s=slide("CONTEXTE INDUSTRIEL","Le moteur asynchrone, cheval de bataille de l'industrie","Les systèmes entraînés par moteurs électriques consomment environ 45 % de l'électricité mondiale (Waide & Brunner, AIE, 2011). Le moteur asynchrone à cage domine : robuste, économique, peu d'entretien. Mais un arrêt imprévu d'un moteur critique (pompe, compresseur, convoyeur) arrête toute une ligne. (≈40 s)")
s.shapes.add_picture("m1.jpg",Inches(6.4),Inches(1.8),width=Inches(6.3))
tx(s,0.6,1.9,5.6,1.2,"≈ 45 %",60,CY,H,True)
tx(s,0.6,3.0,5.6,0.8,"de l'électricité mondiale consommée par les systèmes entraînés par moteurs électriques",15,W)
tx(s,0.6,4.2,5.6,2,"• Pompes, ventilateurs, compresseurs, convoyeurs\n• Robuste et économique, mais pas infaillible\n• Un arrêt imprévu = production perdue + coûts de réparation",15,W)
src(s,"Waide & Brunner (2011), IEA Energy Efficiency Series.")

s=slide("PROBLÉMATIQUE","Les défaillances surviennent… et la maintenance arrive trop tard","Les enquêtes IEEE (1985) et EPRI (Albrecht et al., 1986) donnent une répartition comparable : roulements ≈ 41 %, stator ≈ 36-37 %, rotor ≈ 9-10 %. Le correctif subit la panne ; le préventif remplace des pièces saines. Question : comment détecter tôt et de façon fiable une dégradation, à partir de mesures industrielles, pour planifier l'intervention ? (≈50 s)")
cd=CategoryChartData();cd.categories=["Roulements","Stator","Rotor","Autres"];cd.add_series("Part des défaillances (%)",(41,37,10,12))
ch=s.shapes.add_chart(XL_CHART_TYPE.BAR_CLUSTERED,Inches(0.6),Inches(1.8),Inches(6.2),Inches(4.6),cd).chart
ch.has_legend=False;pl=ch.plots[0];pl.has_data_labels=True;pl.data_labels.font.color.rgb=W;pl.data_labels.font.size=Pt(14);pl.data_labels.position=XL_LABEL_POSITION.OUTSIDE_END
pl.series[0].format.fill.solid();pl.series[0].format.fill.fore_color.rgb=CY
for ax in (ch.category_axis,ch.value_axis):ax.tick_labels.font.color.rgb=W;ax.tick_labels.font.size=Pt(13)
ch.value_axis.has_major_gridlines=False;ch.value_axis.visible=False;ch.category_axis.reverse_order=True
box(s,7.2,1.9,5.5,4.4,line=OR)
tx(s,7.45,2.05,5.1,4.2,"Question de recherche\n\nComment détecter précocement et de manière fiable la dégradation d'un moteur asynchrone à partir de mesures industrielles, afin de planifier la maintenance avant la panne ?",17,W)
src(s,"IEEE Motor Reliability Working Group (1985) ; Albrecht et al. (1986).")

s=slide("OBJECTIFS","Un objectif général, quatre objectifs spécifiques","Pour chaque objectif : méthode, résultat attendu et section correspondante. (≈40 s)")
rows=[("Objectif","Méthode","Résultat attendu","Section"),
("Instrumenter le moteur","Accéléromètres IEPE, PT100, capteurs de courant","Mesures fiables des grandeurs clés","07"),
("Architecture d'acquisition","DAQ rapide + automate + passerelle OPC UA/MQTT","Chaîne de données complète","08"),
("Protocole expérimental","Plan d'essais charge × état × répétitions","Base de données étiquetée","09"),
("Détection par ML","Indicateurs + Isolation Forest + Random Forest","Alerte précoce, faible taux de fausses alarmes","10–11")]
t=s.shapes.add_table(5,4,Inches(0.6),Inches(1.9),Inches(12.1),Inches(4.4)).table
for i,r in enumerate(rows):
    for j,v in enumerate(r):
        c=t.cell(i,j);c.text=v;c.fill.solid();c.fill.fore_color.rgb=PAN if i else RGBColor(0x1C,0x3A,0x52)
        f=c.text_frame.paragraphs[0].runs[0].font;f.size=Pt(15);f.color.rgb=CY if i==0 else W;f.name=B;f.bold=i==0
for j,w in enumerate([3.2,4.3,3.4,1.2]):t.columns[j].width=Inches(w)

s=slide("ÉTAT DE L'ART","Quatre familles d'approches de surveillance","Vibrations : référence pour les roulements (fréquences BPFO/BPFI, analyse d'enveloppe — Randall & Antoni 2011). Thermique : lente mais simple. MCSA : non intrusive, sensible aux barres cassées (Benbouzid 2000 ; Thomson & Fenger 2001). ML : automatise le diagnostic, mais dépend des données (Lei et al. 2020). (≈50 s)")
cards(s,[("Analyse vibratoire","Défauts roulements, balourd, désalignement.\n+ Précoce, référence\n– Capteur + fréquence d'échantillonnage élevée"),
("Surveillance thermique","Surcharge, ventilation, isolation.\n+ Simple, peu coûteuse\n– Réaction lente, peu spécifique"),
("Signature courant (MCSA)","Barres cassées, excentricité, court-circuit.\n+ Non intrusive\n– Signatures faibles, dépend de la charge"),
("Machine Learning","Détection d'anomalie, classification.\n+ Automatise, multi-capteurs\n– Données, généralisation, explicabilité")],h=4.4)
src(s,"Nandi et al. (2005) ; Benbouzid (2000) ; Randall & Antoni (2011) ; Lei et al. (2020).")

s=slide("LE MOTEUR","Anatomie du moteur et indicateurs de défaillance","Parcourir chaque composant et l'indicateur associé. Fréquence de défaut bague extérieure : BPFO = (n/2)·fr·(1 − d/D·cosφ). (≈45 s)")
s.shapes.add_picture("m1.jpg",Inches(0.6),Inches(1.8),width=Inches(7.2))
tx(s,8.2,1.9,4.6,4.6,"Roulements → vibrations à BPFO / BPFI\nStator → échauffement, déséquilibre des courants\nRotor (cage) → bandes latérales (1 ± 2s)·f\nArbre → 1× et 2× (balourd, désalignement)\nVentilateur → hausse de température",15,W)
tx(s,0.6,6.3,7,0.3,"Visuel illustratif (vue éclatée)",10,MU)

s=slide("INSTRUMENTATION","Capteurs : quoi mesurer, où, et pourquoi","L'accéléromètre piézoélectrique IEPE se monte sur les paliers ; la PT100 (IEC 60751) suit l'échauffement ; le capteur à effet Hall ou TC mesure les 3 phases. L'automate ne peut pas échantillonner les vibrations brutes à 25 kHz : d'où une carte d'acquisition dédiée. (≈50 s)")
cards(s,[("Accéléromètre IEPE","Paliers DE / NDE, radial\n0,5 Hz – 10 kHz\nÉchantillonnage ≥ 25,6 kS/s"),
("Sonde PT100","Bobinage / palier\nClasse A, 4–20 mA\n1 mesure / s"),
("Capteur de courant","3 phases (effet Hall / TC)\nMCSA\n≥ 10 kS/s"),
("Vitesse (option)","Codeur / tachymètre\nCalcul du glissement\nRecale les fréquences de défaut")])

s=slide("ARCHITECTURE","De la mesure à la décision de maintenance","Deux chemins : rapide (DAQ → edge, signaux bruts) et lent (automate, 4–20 mA / IO-Link, sécurité et contrôle). Remontée OPC UA / MQTT vers le traitement et le tableau de bord. (≈50 s)")
st=["Moteur","Capteurs","Acquisition\n(DAQ / API)","Passerelle IoT\nOPC UA·MQTT","Traitement\n& ML","Tableau de bord\nmaintenance"]
for i,v in enumerate(st):
    x=0.6+i*2.06;box(s,x,2.6,1.75,1.6,line=CY if i<5 else OR);tx(s,x+0.05,2.9,1.65,1.2,v,14,W,H,True,PP_ALIGN.CENTER)
    if i<5:
        a=s.shapes.add_shape(MSO_SHAPE.RIGHT_ARROW,Inches(x+1.8),Inches(3.2),Inches(0.22),Inches(0.4));a.fill.solid();a.fill.fore_color.rgb=CY;a.line.fill.background()
tx(s,0.6,4.8,12,1.5,"Chemin rapide : vibrations et courants bruts → carte d'acquisition → calcul edge\nChemin lent : températures, états, alarmes → automate (IEC 61131-3) → supervision",15,MU)

s=slide("PROTOCOLE EXPÉRIMENTAL — PROPOSÉ","Plan d'essais proposé (non réalisé à ce stade)","Bien préciser : ce protocole est une proposition, aucune mesure n'a encore été réalisée. Répétitions et découpage par session pour éviter la fuite de données. (≈45 s)")
cards(s,[("1. Conditions","Charge 0 / 50 / 100 %\nÉtats : sain, défaut roulement, balourd"),
("2. Variables","Vibrations, courants, température, vitesse"),
("3. Échantillonnage","25,6 kHz / 10 kHz / 1 Hz\nFenêtres de 1 s"),
("4. Répétitions","10 acquisitions par condition\nOrdre aléatoire"),
("5. Validation","Séparation par session ou par charge")],col=OR)

s=slide("MACHINE LEARNING","Chaîne de traitement des données","Prétraitement (filtrage, fenêtrage), indicateurs (RMS, kurtosis, facteur de crête, énergie d'enveloppe à BPFO/BPFI), Isolation Forest entraîné sur données saines seulement (Liu et al. 2008), Random Forest pour le diagnostic (Breiman 2001). Détection ≠ diagnostic ≠ pronostic. (≈50 s)")
cards(s,[("Prétraitement","Filtrage, fenêtrage, normalisation"),
("Indicateurs","RMS, kurtosis, crête, enveloppe BPFO/BPFI"),
("Détection","Isolation Forest — appris sur l'état sain"),
("Diagnostic","Random Forest — type de défaut"),
("Évaluation","Précision, rappel, F1, fausses alarmes, avance de détection")])

s=slide("RÉSULTATS & DISCUSSION","Comment les résultats seront évalués","Aucun résultat expérimental réel n'est disponible : je ne présente pas de chiffres inventés. Les critères d'évaluation sont définis ; les jeux publics (CWRU) permettent une première validation de la chaîne. (≈55 s)")
box(s,0.6,1.8,12.1,0.6,RGBColor(0x3A,0x24,0x10));tx(s,0.8,1.87,11.7,0.5,"Statut : pas encore de mesures réelles — gabarit de résultats, aucune valeur inventée",15,OR,H,True)
cards(s,[("Détection","Taux de fausses alarmes sur données saines\nAvance de détection avant seuil ISO 20816"),
("Diagnostic","Matrice de confusion, F1 par classe\nValidation croisée par charge"),
("Discussion","Comparer aux résultats publiés sur CWRU (Smith & Randall, 2015)\nAttention à la fuite de données")],y=2.7,h=3.7)

s=slide("LIMITES & DÉFIS","Ce qui peut faire échouer le système","(≈40 s)")
cards(s,[("Capteurs","Montage, bande passante, dérive, bruit EMC du variateur"),
("Données","Peu de données de défaut, étiquetage, conditions variables"),
("Modèle","Généralisation à d'autres moteurs, fausses alarmes"),
("Industrialisation","Cybersécurité OT, intégration GMAO, coût")])

s=slide("PERSPECTIVES","Vers une maintenance intelligente","Jumeau numérique (Tao et al. 2019), edge computing, pronostic de durée de vie restante (RUL). (≈35 s)")
cards(s,[("Jumeau numérique","Modèle synchronisé avec la machine"),
("Temps réel","Surveillance continue"),
("Edge computing","Calcul au plus près du capteur"),
("Pronostic RUL","Estimer la durée de vie restante"),
("Deep learning","Autoencodeurs, CNN sur spectres")],col=CY)

s=slide("CONCLUSION","Conclusion","Récapituler la chaîne et la contribution ; rappeler honnêtement ce qui reste à valider expérimentalement. (≈30 s)")
s.shapes.add_picture("m2.jpg",Inches(7.4),Inches(1.8),width=Inches(5.3))
tx(s,0.6,1.9,6.5,4.6,"• Une architecture complète, de la mesure à la décision\n• Des choix de capteurs justifiés par la physique des défauts\n• Une démarche ML adaptée à la rareté des données de défaut\n• Prochaine étape : validation expérimentale sur banc",17,W)

s=slide(None,None,"Remercier le jury et ouvrir la discussion.")
s.shapes.add_picture("m2.jpg",0,0,width=Inches(13.333))
g=s.shapes.add_shape(MSO_SHAPE.RECTANGLE,0,Inches(2.5),Inches(13.333),Inches(2.5));g.fill.solid();g.fill.fore_color.rgb=BG;g.line.fill.background()
tx(s,0,2.8,13.333,1,"Merci pour votre attention",40,W,H,True,PP_ALIGN.CENTER)
tx(s,0,3.9,13.333,0.6,"Questions & Discussion",22,CY,H,False,PP_ALIGN.CENTER)

s=slide("ANNEXE","Références (APA 7)","Diapositive de réserve.")
tx(s,0.6,1.7,12.1,5,"""Albrecht, P. F., et al. (1986). Assessment of the reliability of motors in utility applications—Updated. IEEE Trans. Energy Conversion, EC-1(1), 39–46.
Benbouzid, M. E. H. (2000). A review of induction motors signature analysis as a medium for faults detection. IEEE Trans. Industrial Electronics, 47(5), 984–993.
Breiman, L. (2001). Random forests. Machine Learning, 45(1), 5–32.
IEEE Motor Reliability Working Group. (1985). Report of large motor reliability survey…, Part I. IEEE Trans. Industry Applications, IA-21(4), 853–864.
Lei, Y., et al. (2020). Applications of machine learning to machine fault diagnosis: A review and roadmap. Mech. Systems and Signal Processing, 138, 106587.
Liu, F. T., Ting, K. M., & Zhou, Z.-H. (2008). Isolation forest. Proc. IEEE ICDM, 413–422.
Nandi, S., Toliyat, H. A., & Li, X. (2005). Condition monitoring and fault diagnosis of electrical motors—A review. IEEE Trans. Energy Conversion, 20(4), 719–729.
Randall, R. B., & Antoni, J. (2011). Rolling element bearing diagnostics—A tutorial. Mech. Systems and Signal Processing, 25(2), 485–520.
Smith, W. A., & Randall, R. B. (2015). Rolling element bearing diagnostics using the CWRU data: A benchmark study. MSSP, 64–65, 100–131.
Tao, F., et al. (2019). Digital twin in industry: State-of-the-art. IEEE Trans. Industrial Informatics, 15(4), 2405–2415.
Thomson, W. T., & Fenger, M. (2001). Current signature analysis to detect induction motor faults. IEEE Industry Applications Magazine, 7(4), 26–34.
Waide, P., & Brunner, C. U. (2011). Energy-efficiency policy opportunities for electric motor-driven systems. IEA.""",11,W)
p.save("Soutenance_Maintenance_Predictive.pptx")
