# Catálogo editorial de demonstração

O perfil `demo` tem uma edição editorial com 400 POIs ficcionais em 40
zonas de 10 cidades. Os nomes, descrições e reviews foram escritos como
ficção de demonstração. Os nomes de zonas e as referências geográficas
ajudam a explorar o mapa. A colocação usa deslocamentos pequenos e
determinísticos à volta de âncoras de terra ou de acessos à margem. As
coordenadas são aproximadas e a verificação de distância às âncoras não
equivale a uma validação cartográfica dos limites de cada local.
[Perfil de água balnear de Adaúfe](https://bandeiraazul.abaae.pt/plataforma/public/beaches/291/profile/Adaufe_PTCP3J%20%2824%29.pdf#page=1) ·
[APA, perfil de Rebolim](https://apambiente.pt/sites/default/files/_SNIAMB_A_APA/Comunicacao/Epoca_balnear/PerfisAB/ARH_Centro/PerfisAguasBalnearesBilingues/COIMBRA/Rebolim_PTCX8M.pdf#page=1)

As seis categorias são representadas e Praia só aparece nas zonas com
referência costeira ou fluvial. Os embeddings de 384 dimensões usam o
mesmo modelo multilingual E5 e o mesmo ID que o POI em PostgreSQL.
O código preserva a geração do `small`, do `benchmark` e do `demo`
clássico. A edição editorial inclui uma versão no namespace.
As imagens mantêm os [créditos e licenças](../frontend/assets/README.md)
e são apresentadas como inspiração de categoria.

## Carregar e verificar

Executar na raiz do repositório, com o Docker Desktop, a `.env` local e a
`.venv` instaladas.

```powershell
./scripts/demo.ps1 -Edition editorial -Mode load
./scripts/demo.ps1 -Edition editorial -Mode verify
./scripts/demo.ps1 -Edition editorial -Mode status
```

O projeto Compose `smart-tourism-editorial` usa volumes próprios e portas
25438 (PostgreSQL), 47023 (MongoDB), 26343 (Qdrant HTTP) e 26344 (Qdrant
gRPC). O modo `verify` confere os POIs canónicos, associações, documentos,
projeções de ratings, vetores, payloads e trabalhos concluídos.

Depois de a verificação passar, abrir terminais separados:

```powershell
# Terminal 1
./scripts/demo.ps1 -Edition editorial -Mode api
# Terminal 2
./scripts/demo.ps1 -Edition editorial -Mode frontend
```

A [pré-visualização editorial](http://127.0.0.1:18538) usa a
[API editorial](http://127.0.0.1:18038/docs).
O [demo clássico](http://127.0.0.1:18536) e o
[small](http://127.0.0.1:8501) continuam nos endereços anteriores.

## Trocar e voltar atrás

Para a demonstração, basta abrir a pré-visualização editorial. Isso troca
o ambiente para quem está a demonstrar sem alterar o endereço dos outros
dashboards. Se houver necessidade de usar uma instância de Streamlit
existente, termina o respetivo processo pelo terminal onde foi iniciado
e volta a arrancá-lo com `TOURISM_API_URL=http://127.0.0.1:18038` e
`TOURISM_EDITORIAL_DEMO=1`. Não reutilizes um link com o parâmetro
`demo` de outro ambiente, pois os identificadores mudam entre edições.

Por exemplo, para reutilizar a porta do `small` depois de parar apenas
o Streamlit que a ocupa:

```powershell
$env:TOURISM_API_URL = 'http://127.0.0.1:18038'
$env:TOURISM_EDITORIAL_DEMO = '1'
./.venv/Scripts/python -m streamlit run frontend/app.py --server.address 127.0.0.1 --server.port 8501
```

Para voltar atrás, abre o dashboard anterior ou reinicia a instância
apontando para a API anterior, em 8000 para `small` ou 18036 para o demo
clássico. Remove `TOURISM_EDITORIAL_DEMO` desse terminal. A troca ocorre
na ligação do frontend e pode ser revertida sem migrar dados.

## Amostra do catálogo

| Zona | Nome ficcional | Categoria | Descrição gerada |
|---|---|---|---|
| Porto · Bonfim | Mesa da Travessa das Dálias | Restaurante | Entre uma sopa da época e uma sobremesa de colher, o almoço ganha o ritmo de uma refeição de bairro. Bom pretexto para uma refeição de partilha. Se estiver no Bonfim, no Porto, vale a pena deixar tempo para este desvio. |
| Braga · Gualtar | Solar do Pomar Alto | Monumento | Os detalhes mais discretos ficam ao nível dos olhos. Percorrer a frente devagar revela cantos e molduras fáceis de perder. Um bom desvio num passeio a pé pelo bairro. Se estiver em Gualtar, em Braga, vale a pena deixar tempo para este desvio. |
| Lisboa · Belém | Galeria da Calçada dos Círios | Museu | Uma paragem para intercalar com outras visitas em Belém, em Lisboa. Há tempo para reparar no que muda de sala para sala, do papel e da fotografia às peças em madeira. |
| Coimbra · Baixa | Varanda da Rouparia Velha | Miradouro | É um bom lugar para pousar a mochila e observar como as ruas, as encostas e o céu entram no mesmo quadro. Funciona melhor como uma pausa no passeio. Se estiver na Baixa, em Coimbra, vale a pena deixar tempo para este desvio. |
| Ponta Delgada · Praia do Pópulo | Praia do Areal Negro | Praia | Uma paragem para intercalar com outras visitas na Praia do Pópulo, em Ponta Delgada. Vale a pena seguir a margem um pouco antes de escolher onde ficar. A paisagem muda consoante o ponto de vista. |
