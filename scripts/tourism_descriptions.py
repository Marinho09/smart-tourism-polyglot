"""Compatible Portuguese/English descriptions for the synthetic POI categories."""

# Each category supplies features and activities that can reasonably coexist.
DETAILS = {
    "museum": (
        (("um acervo de azulejaria", "a collection of painted tiles"), ("salas de arqueologia", "archaeology galleries"),
         ("uma coleção de fotografia", "a photography collection"), ("peças de arte sacra", "religious art"),
         ("um arquivo de história local", "a local history archive")),
        (("visitas guiadas", "guided tours"), ("oficinas de desenho", "drawing workshops"),
         ("exposições temporárias", "temporary exhibitions"), ("percursos com audioguia", "audio-guided routes"),
         ("sessões de contos", "storytelling sessions")),
    ),
    "park": (
        (("jardins com plantas autóctones", "native plant gardens"), ("um bosque de sobreiros", "a cork oak grove"),
         ("um lago com aves aquáticas", "a pond with waterbirds"), ("um pomar comunitário", "a community orchard"),
         ("prados com flores silvestres", "wildflower meadows")),
        (("caminhadas à sombra", "shaded walks"), ("observação de aves", "birdwatching"),
         ("piqueniques", "picnics"), ("passeios de bicicleta", "bike rides"),
         ("percursos de interpretação da natureza", "nature trails")),
    ),
    "restaurant": (
        (("comida tradicional portuguesa", "traditional Portuguese food"), ("peixe do dia", "the catch of the day"),
         ("receitas regionais de forno", "regional oven-baked dishes"), ("petiscos sazonais", "seasonal small plates"),
         ("sobremesas conventuais", "traditional convent sweets")),
        (("provas de produtos locais", "local produce tastings"), ("almoços com menus de época", "seasonal lunch menus"),
         ("refeições de partilha", "sharing meals"), ("jantares de cozinha regional", "regional dinners"),
         ("lanches com pão artesanal", "snacks with artisan bread")),
    ),
    "monument": (
        (("arcadas de pedra", "stone arcades"), ("uma fachada barroca", "a Baroque façade"),
         ("vestígios de antigas muralhas", "remains of old walls"), ("painéis de azulejos", "tile panels"),
         ("um pátio manuelino", "a Manueline courtyard")),
        (("roteiros de património", "heritage walks"), ("visitas de arquitetura", "architecture tours"),
         ("sessões de fotografia", "photography sessions"), ("percursos históricos", "historical trails"),
         ("leituras sobre a história local", "readings about local history")),
    ),
    "viewpoint": (
        (("uma varanda panorâmica", "a panoramic terrace"), ("um caminho entre rochas", "a path through rocky outcrops"),
         ("um terraço abrigado", "a sheltered terrace"), ("um trilho de encosta", "a hillside trail"),
         ("um mirante entre árvores", "a lookout among trees")),
        (("passeios ao nascer do sol", "sunrise walks"), ("pausas para apreciar a paisagem", "scenic breaks"),
         ("fotografia de paisagem", "landscape photography"), ("observação do pôr do sol", "sunset viewing"),
         ("roteiros pedestres curtos", "short walking routes")),
    ),
    "beach": (
        (("uma zona de areia junto à água", "a sandy area beside the water"),
         ("um areal aberto", "an open stretch of beach"), ("uma margem abrigada", "a sheltered shore"),
         ("um passadiço", "a boardwalk"), ("uma orla com vegetação", "a shore lined with vegetation")),
        (("passeios junto à água", "waterside walks"), ("jogos na areia", "games on the sand"),
         ("descanso à beira de água", "waterside relaxation"), ("fotografia ao pôr do sol", "sunset photography"),
         ("passeios pela margem", "walks along the shore")),
    ),
}

ATMOSPHERES = (
    ("Ambiente tranquilo e relaxante", "Quiet and relaxing atmosphere"),
    ("Ambiente animado nas tardes de fim de semana", "Lively on weekend afternoons"),
    ("Ambiente sossegado nas primeiras horas da manhã", "Peaceful in the early morning"),
    ("Ambiente acolhedor em dias úteis", "Welcoming on weekdays"),
    ("Ambiente descontraído ao fim do dia", "Laid-back late in the day"),
    ("Ambiente calmo fora das horas de maior afluência", "Calm outside peak hours"),
)
AUDIENCES = (
    ("Adequado para famílias com crianças", "Family-friendly and suitable for children"),
    ("Uma paragem para casais", "A stop for couples"),
    ("Uma opção para pequenos grupos", "An option for small groups"),
    ("Adequado para quem viaja sozinho", "Suitable for solo travellers"),
    ("Uma opção para visitantes de várias gerações", "An option for visitors of different generations"),
)
PACE = (
    ("Permite uma visita ao próprio ritmo", "Take the visit at your own pace"),
    ("Encaixa num roteiro de meio dia", "Fits into a half-day itinerary"),
    ("Funciona como uma paragem entre duas atividades", "Works as a stop between activities"),
    ("Vale a pena reservar tempo para explorar com calma", "Allow some time to explore without rushing"),
    ("Combina com um passeio pela zona", "Pairs well with a walk around the area"),
)


def describe(rng, slug, city, shore, english):
    features, activities = DETAILS[slug]
    feature, activity, mood, audience, pace = (
        rng.choice(variants)[english] for variants in (features, activities, ATMOSPHERES, AUDIENCES, PACE)
    )
    if slug == "beach":
        place = ("Atlantic beach" if shore == "coast" else "Freshwater beach") if english else (
            "Praia atlântica" if shore == "coast" else "Praia fluvial")
    else:
        place = "Tourism stop" if english else "Paragem turística"
    if english:
        return f"{place} near {city} with {feature}. The visit includes {activity}. {mood}. {audience}. {pace}."
    return f"{place} perto de {city} com {feature}. A visita inclui {activity}. {mood}. {audience}. {pace}."
