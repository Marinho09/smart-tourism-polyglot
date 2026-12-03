"""Named demo areas with approximate centres (longitude, latitude).

The areas are real reference points. They do not describe the boundaries or
amenities of real POIs. A shore tag enables the synthetic beach category.
"""

DEMO_ZONES = {
    "Porto": (
        ("Ribeira", -8.613, 41.141, None),
        ("Cedofeita", -8.621, 41.153, None),
        ("Bonfim", -8.598, 41.151, None),
        ("Foz do Douro", -8.683, 41.151, "coast"),
    ),
    "Braga": (
        ("Sé", -8.427, 41.550, None),
        ("São Vicente", -8.424, 41.557, None),
        ("Gualtar", -8.394, 41.559, None),
        ("Adaúfe", -8.398, 41.602, "freshwater"),
    ),
    "Aveiro": (
        ("Beira-Mar", -8.655, 40.644, None),
        ("Glória", -8.651, 40.636, None),
        ("Esgueira", -8.631, 40.651, None),
        ("São Jacinto", -8.741, 40.665, "coast"),
    ),
    "Coimbra": (
        ("Alta", -8.426, 40.208, None),
        ("Baixa", -8.430, 40.209, None),
        ("Santa Clara", -8.435, 40.200, None),
        ("Rebolim", -8.415, 40.192, "freshwater"),
    ),
    "Lisboa": (
        ("Alfama", -9.128, 38.711, None),
        ("Belém", -9.208, 38.696, None),
        ("Ajuda", -9.197, 38.708, None),
        ("Parque das Nações", -9.094, 38.769, None),
    ),
    "Sintra": (
        ("Vila de Sintra", -9.391, 38.797, None),
        ("São Pedro de Penaferrim", -9.381, 38.792, None),
        ("Colares", -9.450, 38.800, None),
        ("Praia das Maçãs", -9.470, 38.825, "coast"),
    ),
    "Évora": (
        ("Centro Histórico", -7.909, 38.572, None),
        ("Malagueira", -7.928, 38.568, None),
        ("Bacelo", -7.906, 38.586, None),
        ("Horta das Figueiras", -7.919, 38.555, None),
    ),
    "Faro": (
        ("Vila Adentro", -7.932, 37.013, None),
        ("Montenegro", -7.972, 37.031, None),
        ("Conceição", -7.914, 37.068, None),
        ("Praia de Faro", -7.992, 37.005, "coast"),
    ),
    "Funchal": (
        ("Sé", -16.909, 32.648, None),
        ("Santa Maria Maior", -16.899, 32.649, None),
        ("Monte", -16.902, 32.679, None),
        ("Praia Formosa", -16.951, 32.637, "coast"),
    ),
    "Ponta Delgada": (
        ("São Sebastião", -25.669, 37.740, None),
        ("São Pedro", -25.660, 37.744, None),
        ("São Roque", -25.634, 37.751, None),
        ("Praia do Pópulo", -25.619, 37.750, "coast"),
    ),
}
