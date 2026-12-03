"""Fictional Portuguese place names and visitor copy for the editorial demo."""

MOTIFS = {
    "Porto": (("da Escada Curva", "do Cais de Cantaria"), ("do Largo das Faias", "da Oficina Azul"),
              ("da Travessa das Dálias", "do Pátio do Linho"), ("da Brisa Salgada", "dos Degraus do Mar")),
    "Braga": (("da Pedra Lavrada", "do Adro dos Ciprestes"), ("do Largo das Andorinhas", "da Alameda dos Cedros"),
              ("do Pomar Alto", "da Eira Nova"), ("do Cávado Manso", "da Margem das Amieiras")),
    "Aveiro": (("da Ria Serena", "do Pátio dos Remadores"), ("das Glicínias Brancas", "da Travessa do Sal"),
               ("da Ponte das Íris", "do Vale dos Salgueiros"), ("das Dunas Claras", "do Pinhal do Vento")),
    "Coimbra": (("das Escadas de Cal", "do Pátio dos Cadernos"), ("da Rouparia Velha", "do Beco das Pavias"),
                ("do Terreiro das Nespereiras", "da Encosta dos Limoeiros"), ("do Mondego Manso", "da Curva dos Choupos")),
    "Lisboa": (("da Viela das Figueiras", "do Adro da Luz Mansa"), ("da Calçada dos Círios", "do Passeio das Cordas"),
               ("do Pátio das Romãs", "da Travessa das Cantarias"), ("da Doca Serena", "da Alameda das Marés")),
    "Sintra": (("do Bosque da Névoa", "da Ladeira das Urzes"), ("do Adro dos Pilriteiros", "da Quinta dos Fetos"),
               ("da Vinha do Poente", "do Vale da Névoa"), ("da Enseada Clara", "das Arribas do Poente")),
    "Évora": (("do Pátio dos Odres", "da Travessa da Cal"), ("do Muro Branco", "das Sombras Compridas"),
              ("da Eira das Amendoeiras", "da Rua das Malvas"), ("da Horta dos Marmelos", "do Tanque da Nora")),
    "Faro": (("do Adro das Conchas", "do Beco das Candeias"), ("da Eira dos Loureiros", "do Cerro Baixo"),
             ("do Pomar das Alfarrobas", "das Laranjeiras Bravas"), ("do Areal da Ria", "das Dunas do Poente")),
    "Funchal": (("da Travessa do Bordado", "do Pátio das Bananeiras"), ("do Beco das Estrelícias", "do Cais das Lapinhas"),
                ("da Encosta das Camélias", "do Vale dos Fetos"), ("dos Seixos Escuros", "da Ponta dos Calhaus")),
    "Ponta Delgada": (("da Rua dos Basaltos", "do Adro das Lajes"), ("da Travessa dos Baleeiros", "do Pátio das Hortênsias"),
                      ("do Caminho das Criptomérias", "do Mar de São Roque"), ("do Areal Negro", "das Rochas do Atlântico")),
}

ZONE_LOCATIONS = {
    "Porto": ("na Ribeira", "em Cedofeita", "no Bonfim", "na Foz do Douro"),
    "Braga": ("na Sé", "em São Vicente", "em Gualtar", "em Adaúfe"),
    "Aveiro": ("no Beira-Mar", "na Glória", "em Esgueira", "em São Jacinto"),
    "Coimbra": ("na Alta", "na Baixa", "em Santa Clara", "no Rebolim"),
    "Lisboa": ("em Alfama", "em Belém", "na Ajuda", "no Parque das Nações"),
    "Sintra": ("na Vila de Sintra", "em São Pedro de Penaferrim", "em Colares", "na Praia das Maçãs"),
    "Évora": ("no Centro Histórico", "na Malagueira", "no Bacelo", "na Horta das Figueiras"),
    "Faro": ("na Vila Adentro", "no Montenegro", "na Conceição", "na Praia de Faro"),
    "Funchal": ("na Sé", "em Santa Maria Maior", "no Monte", "na Praia Formosa"),
    "Ponta Delgada": ("em São Sebastião", "em São Pedro", "em São Roque", "na Praia do Pópulo"),
}

NAME_FORMS = {
    "restaurant": ("Tasca", "Cozinha", "Mesa"),
    "viewpoint": ("Miradouro", "Varanda", "Terraço"),
    "museum": ("Museu", "Casa das Artes", "Galeria"),
    "park": ("Jardim", "Parque", "Bosque"),
    "beach": ("Praia", "Areia", "Enseada"),
    "monument": ("Solar", "Capela", "Pórtico"),
}

OPENINGS = {
    "restaurant": (
        "O pão chega à mesa antes de se decidir o resto do almoço. A ideia é pedir dois petiscos e ir partilhando.",
        "Uma mesa pequena, pratos de forno e conversa sem pressa são o ponto de partida para esta pausa.",
        "Entre uma sopa da época e uma sobremesa de colher, o almoço ganha o ritmo de uma refeição de bairro.",
        "Há uma maneira simples de começar: escolher um prato de tacho e deixar os acompanhamentos chegarem ao centro da mesa.",
        "O interesse da cozinha está nos contrastes: caldo quente, ervas frescas e pão para aproveitar o molho.",
        "Para quem gosta de provar um pouco de tudo, faz sentido dividir os pratos e guardar espaço para um doce.",
    ),
    "viewpoint": (
        "A vista abre-se aos poucos à medida que o caminho sobe. Vale a pena esperar que os olhos se habituem à distância.",
        "Da borda do terraço distinguem-se os planos da paisagem: primeiro os telhados e depois o horizonte.",
        "O interesse deste recanto está na mudança de luz. Uma visita breve pode render enquadramentos muito diferentes.",
        "Em vez de procurar um único ângulo, percorra a pequena varanda e repare no que aparece entre as árvores.",
        "É um bom lugar para pousar a mochila e observar como as ruas, as encostas e o céu entram no mesmo quadro.",
        "O caminho faz uma curva e a paisagem surge de repente, com espaço para ficar alguns minutos a olhar.",
    ),
    "museum": (
        "As peças de uso diário dão o mote: comparar materiais, marcas de desgaste e pequenos pormenores de fabrico.",
        "Um percurso entre fotografias e objetos de oficina convida a imaginar como se trabalhava no bairro.",
        "Olhando de perto, os painéis de azulejo deixam ver diferenças de cor e de pincelada que passam despercebidas à distância.",
        "A visita funciona como uma leitura aos poucos: escolher um objeto, ler a legenda e voltar a observá-lo.",
        "As vitrinas juntam ferramentas e desenhos. O mais interessante é seguir o caminho entre a ideia e o objeto acabado.",
        "Há tempo para reparar no que muda de sala para sala, do papel e da fotografia às peças em madeira.",
    ),
    "park": (
        "Um caminho entre árvores dá vontade de abrandar. Os bancos são uma pausa natural antes de continuar o passeio.",
        "Os canteiros marcam o ritmo do percurso; quem prefere andar mais pode dar a volta pelo caminho exterior.",
        "É um passeio feito de pequenos desvios: uma alameda, uma clareira e um recanto onde se ouvem pássaros.",
        "A sombra muda de um lado para o outro do jardim. Pode valer a pena voltar pelo caminho diferente.",
        "Entre os arbustos e as árvores mais altas, há espaço para alternar caminhada e descanso.",
        "O percurso funciona bem sem itinerário: seguir o caminho mais calmo e parar onde a luz entra por entre as folhas.",
    ),
    "beach": (
        "Vale a pena seguir a margem um pouco antes de escolher onde ficar. A paisagem muda consoante o ponto de vista.",
        "A melhor maneira de apreciar esta orla é percorrê-la devagar e observar a transição da terra para a água.",
        "Entre uma pausa na margem e uma caminhada curta, há espaço para aproveitar a luz e o som da água.",
        "O interesse está nos detalhes junto à margem: as texturas, os reflexos e a mudança da luz quando passam nuvens.",
        "Escolher um ponto seco para observar a água permite apreciar a paisagem sem prolongar muito o desvio.",
        "A orla sugere uma volta curta a pé, com tempo para descansar e olhar a paisagem a partir de terra firme.",
    ),
    "monument": (
        "A cantaria merece uma segunda olhadela: a forma como os vãos se repetem muda o ritmo da fachada.",
        "A visita começa do lado de fora. Afastar-se alguns passos ajuda a perceber a proporção entre a entrada e o resto do conjunto.",
        "Entre o pátio e a entrada, vale a pena procurar as diferenças de textura e de cor nas pedras.",
        "Os detalhes mais discretos ficam ao nível dos olhos. Percorrer a frente devagar revela cantos e molduras fáceis de perder.",
        "A luz rasante põe em evidência o relevo da fachada. Um pequeno desvio a pé permite observá-la de mais de um ângulo.",
        "O interesse deste conjunto está no contraste entre a sobriedade das paredes e o trabalho junto aos vãos.",
    ),
}

VISIT_NOTES = {
    "restaurant": ("Uma paragem para quem gosta de comer sem pressa.", "Bom pretexto para uma refeição de partilha."),
    "viewpoint": ("Leve algum tempo para olhar antes de tirar fotografias.", "Funciona melhor como uma pausa no passeio."),
    "museum": ("Uma ideia para uma visita curta, especialmente se gostar de artes e ofícios.",
               "Escolha uma sala para explorar com mais atenção."),
    "park": ("Deixe espaço no roteiro para uma pausa à sombra.", "Uma opção para um passeio tranquilo em família."),
    "beach": ("Uma pausa de praia atlântica no roteiro.", "Uma pausa de praia fluvial perto da cidade."),
    "monument": ("Um bom desvio num passeio a pé pelo bairro.", "Leve a máquina fotográfica se gosta de arquitetura."),
}

LAND_CENTRES = {
    ("Porto", "Ribeira"): (-8.6139, 41.1418),
    ("Porto", "Foz do Douro"): (-8.6829, 41.1549),
    ("Braga", "Adaúfe"): (-8.4051, 41.6091),
    ("Aveiro", "São Jacinto"): (-8.7330, 40.6618),
    ("Coimbra", "Rebolim"): (-8.4163, 40.1799),
    ("Sintra", "Praia das Maçãs"): (-9.4658, 38.8257),
    ("Faro", "Praia de Faro"): (-7.9940, 37.0067),
    ("Funchal", "Praia Formosa"): (-16.9512, 32.6390),
    ("Ponta Delgada", "Praia do Pópulo"): (-25.6146, 37.7507),
}

# Approach points on the land side of each shore, separate from urban POIs.
SHORE_APPROACHES = {
    ("Porto", "Foz do Douro"): (-8.6854, 41.1550),
    ("Braga", "Adaúfe"): (-8.4057, 41.6098),
    ("Aveiro", "São Jacinto"): (-8.7440, 40.6642),
    ("Coimbra", "Rebolim"): (-8.4174, 40.1794),
    ("Sintra", "Praia das Maçãs"): (-9.4683, 38.8254),
    ("Faro", "Praia de Faro"): (-7.9942, 37.0061),
    ("Funchal", "Praia Formosa"): (-16.9520, 32.6382),
    ("Ponta Delgada", "Praia do Pópulo"): (-25.6166, 37.7504),
}


def editorial_copy(slug, city, district, city_index, cycle, shore, rng):
    motif = MOTIFS[city][district][cycle % 2]
    forms = NAME_FORMS[slug]
    name = f"{forms[(district + city_index + cycle) % len(forms)]} {motif}"
    opening = OPENINGS[slug][(district + city_index + cycle) % len(OPENINGS[slug])]
    variety = district + city_index + cycle + tuple(NAME_FORMS).index(slug)
    city_location = "no Porto" if city == "Porto" else f"em {city}"
    location_name = f"{ZONE_LOCATIONS[city][district]}, {city_location}"
    location = (
        f"Inclua este recanto num passeio {location_name}.",
        f"Uma paragem para intercalar com outras visitas {location_name}.",
        f"Se estiver {location_name}, vale a pena deixar tempo para este desvio.",
    )[variety % 3]
    notes = VISIT_NOTES[slug]
    note = notes[int(shore == "freshwater")] if slug == "beach" else rng.choice(notes)
    parts = (
        (opening, location, note),
        (location, opening),
        (opening, note, location),
    )[variety % 3]
    return name, " ".join(parts)


def editorial_coordinates(slug, city, zone, centre, rng):
    if slug == "beach":
        anchor, spread = SHORE_APPROACHES[(city, zone)], .00010
    elif (city, zone) in LAND_CENTRES:
        anchor, spread = LAND_CENTRES[(city, zone)], .00022
    else:
        anchor, spread = centre, .0010
    return tuple(round(axis + rng.uniform(-spread, spread), 6) for axis in anchor)


def editorial_review(rng, rating, subject):
    comments = (
        ("Acabei por sair mais cedo; esperava que a visita rendesse mais.", "O desvio acabou por saber a pouco."),
        ("Gostei da ideia, mas a visita ficou aquém do que esperava.", "Se voltasse ao bairro, faria outra paragem."),
        ("Valeu a breve paragem, embora não tenha sido a parte preferida do passeio.",
         "Encaixou bem no roteiro. Para mim, chegou uma visita curta."),
        ("Foi uma das paragens mais agradáveis do percurso. Ainda bem que reservei algum tempo.",
         "Fiquei mais tempo do que tinha previsto. Recomendo a quem gosta de passear com calma."),
        ("Foi a minha paragem favorita do dia. Voltaria com mais tempo.",
         "Guardei este sítio para uma próxima visita. Soube bem sair do roteiro habitual."),
    )
    return f"{subject}. {rng.choice(comments[rating - 1])}"
