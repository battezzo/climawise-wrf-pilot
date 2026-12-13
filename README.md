# Piloto WRF ClimaWise de 3 km

Piloto experimental para São Paulo e sul de Minas, com grade regional de 3 km (151 × 121 pontos) e WRF 4.7.1/WPS 4.7.0. O disparo manual integra da hora +3 à +6 do ICON e guarda só a carta final. A rotina diária tem início agendado para 10h17 de Brasília, usa ICON 06 UTC e integra de +9 a +15 h: 12h–18h de validade em Brasília, com cartas horárias. A hora de término do cálculo depende do runner e da disponibilidade dos dados. O GitHub Actions guarda cartas, manifesto e medições após validação. O piloto não atualiza o site nem envia dados ao Supabase.

Dados meteorológicos do [ICON Global / DWD](https://opendata.dwd.de/weather/nwp/icon/grib/). Geografia de [WPS / NCAR](https://www2.mmm.ucar.edu/wrf/site/geog_data.html), [IBGE](https://servicodados.ibge.gov.br/api/docs/malhas?versao=3) e [Natural Earth](https://www.naturalearthdata.com/).
