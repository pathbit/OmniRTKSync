"""A página de variantes de gateway tem de existir, estar ligada e bater com o código.

Quem chega com um fork ou uma reescrita do gateway procura uma resposta só:
funciona, e o que eu configuro? A resposta mora em `docs/wiki/Gateway-Variants.md`.
Se a página some, deixa de ser ligada pelo índice, perde a linha de uma variante
medida, deixa de citar um gateway que a recusa do código nomeia, ou passa a
listar os lugares da chave de cifra numa ordem que o código não segue, nada mais
quebra — e o leitor fica sem ela, ou com a ordem errada na mão.
"""

import os
import re
import sqlite3
import tempfile
import unittest.mock

from omni_rtksync.gateway import (
    ARQUIVOS_DE_ESTADO_JSON,
    ARQUIVOS_DE_SEGREDOS_DO_GATEWAY,
    ORIGEM_AMBIENTE,
    banco_utilizavel,
    chave_de_cifra,
)
from omni_rtksync.identidade import NOME_DO_GATEWAY

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WIKI = os.path.join(RAIZ, "docs", "wiki")
PAGINA = "Gateway-Variants.md"
DIVISOR_DE_IDIOMA = "# Em português"

# Uma linha da tabela de compatibilidade por variante medida. O marcador é o que
# identifica a variante na primeira coluna, escrito igual nas duas metades.
VARIANTES = {
    "o gateway original": NOME_DO_GATEWAY,
    "reescrita em Rust com o mesmo banco": "heterion-router",
    "reescrita em Go": "gomniroute",
    "reescrita em Rust com estado em JSON": "omniroute-rust",
}

# O que cada recusa nomeia: o gateway esperado, o projeto recusado pelo nome e
# os dois tipos de armazenamento. Lido das mensagens, nunca repetido aqui.
NOMES_NAS_RECUSAS = (
    r"schema do ([\w-]+)",
    r"Projetos como o ([\w-]+)",
    r"estado em arquivos ([A-Z]+)\b",
    r"não tem ([\w-]+\.sqlite)",
    r"[Bb]anco ([A-Z]\w+)",
)


def ler(nome: str) -> str:
    with open(os.path.join(WIKI, nome), encoding="utf-8") as f:
        return f.read()


def metades() -> list:
    """A página em inglês e a mesma página em português."""
    texto = ler(PAGINA)
    assert DIVISOR_DE_IDIOMA in texto, f"{PAGINA} sem a metade em português"
    return texto.split(DIVISOR_DE_IDIOMA, 1)


def primeira_tabela(texto: str) -> list:
    """A primeira célula de cada linha da primeira tabela: a de compatibilidade."""
    celulas = []
    for linha in texto.splitlines():
        if linha.startswith("|"):
            if not linha.startswith("| :---"):
                celulas.append(linha.split("|")[1])
        elif celulas:
            break
    return celulas


def itens_numerados(texto: str) -> list:
    return [linha for linha in texto.splitlines() if re.match(r"\d+\. ", linha)]


def recusas_do_codigo() -> list:
    """Os motivos que `banco_utilizavel` devolve, provocados numa pasta temporária."""
    motivos = []
    with tempfile.TemporaryDirectory() as pasta:
        # Mesmo nome de arquivo e de tabela, outro schema: `id` inteiro.
        outro_schema = os.path.join(pasta, "outro-schema.sqlite")
        conn = sqlite3.connect(outro_schema)
        conn.execute("CREATE TABLE provider_connections (id INTEGER PRIMARY KEY)")
        conn.commit()
        conn.close()
        motivos.append(banco_utilizavel(outro_schema))

        # Estado em arquivos JSON, e nenhum banco.
        em_json = os.path.join(pasta, "em-json")
        os.mkdir(em_json)
        with open(os.path.join(em_json, ARQUIVOS_DE_ESTADO_JSON[0]), "w", encoding="utf-8") as f:
            f.write("{}")
        motivos.append(banco_utilizavel(os.path.join(em_json, "banco.sqlite")))

        # Pasta vazia.
        vazia = os.path.join(pasta, "vazia")
        os.mkdir(vazia)
        motivos.append(banco_utilizavel(os.path.join(vazia, "banco.sqlite")))

        # Um arquivo que não é banco.
        nao_e_banco = os.path.join(pasta, "texto.sqlite")
        with open(nao_e_banco, "w", encoding="utf-8") as f:
            f.write("isto não é um banco\n" * 64)
        motivos.append(banco_utilizavel(nao_e_banco))

    assert not any(ok for ok, _ in motivos), "um banco inutilizável foi aceito"
    return [motivo for _, motivo in motivos]


def recusas_como_a_pagina_as_cita() -> list:
    """Cada recusa de `banco_utilizavel`, com o caminho trocado pelo marcador que a página usa.

    A página cita as frases letra por letra, com `<DB_PATH>`, `<pasta>`,
    `<coluna>`, `<uid>` e `<dono>` no lugar do que muda de instalação para
    instalação. O que o código devolve entre parênteses depois de "não é um
    banco SQLite" é texto do SQLite, e a página o abrevia com `(...)`.
    """
    citadas = []
    with tempfile.TemporaryDirectory() as pasta:
        banco = os.path.join(pasta, "storage.sqlite")

        def recusa() -> str:
            aceito, motivo = banco_utilizavel(banco)
            assert not aceito, "um banco inutilizável foi aceito"
            return motivo.replace(banco, "<DB_PATH>").replace(pasta, "<pasta>")

        def cria(colunas: str) -> None:
            if os.path.exists(banco):
                os.remove(banco)
            conn = sqlite3.connect(banco)
            conn.execute(f"CREATE TABLE {colunas}")
            conn.commit()
            conn.close()

        citadas.append(recusa())  # não há arquivo, nem estado em JSON ao lado

        estado = os.path.join(pasta, "dashboard-auth.json")
        with open(estado, "w", encoding="utf-8") as f:
            f.write("{}")
        citadas.append(recusa())  # estado em JSON, e nenhum banco
        os.remove(estado)

        cria("provider_connections (id INTEGER PRIMARY KEY)")
        citadas.append(recusa())  # o schema do gomniroute

        cria("outra_tabela (id TEXT)")
        citadas.append(re.search(r": (falta a tabela [\w.]+)\. ", recusa()).group(1))

        cria("provider_connections (id TEXT PRIMARY KEY)")
        falta = re.search(r": (falta a coluna [\w.]+)\. ", recusa()).group(1)
        citadas.append(falta.rsplit(".", 1)[0] + ".<coluna>")

        with unittest.mock.patch("omni_rtksync.gateway.os.access", return_value=False):
            sem_leitura = recusa()
        uid = os.getuid()
        citadas.append(
            sem_leitura.replace(f"com uid {uid} e", "com uid <uid> e").replace(f"ao uid {uid}.", "ao uid <dono>.")
        )

        os.remove(banco)
        with open(banco, "w", encoding="utf-8") as f:
            f.write("isto não é um banco\n" * 64)
        citadas.append(recusa().split("(", 1)[0] + "(...)")

        # De onde a chave veio: a mesma linha de log, com a pasta do exemplo.
        for nome in ARQUIVOS_DE_SEGREDOS_DO_GATEWAY:
            with open(os.path.join(pasta, nome), "w", encoding="utf-8") as f:
                f.write("STORAGE_ENCRYPTION_KEY=valor-falso\n")
            with unittest.mock.patch.dict(os.environ, {"STORAGE_ENCRYPTION_KEY": ""}):
                citadas.append("origem = " + chave_de_cifra(banco)[1].replace(pasta, "/app/data"))
            os.remove(os.path.join(pasta, nome))
    return citadas


def ordem_da_chave_no_codigo() -> list:
    """Os lugares de onde a chave de cifra é lida, na ordem que `chave_de_cifra` segue.

    A ordem é medida: os lugares começam todos preenchidos (com valores falsos)
    e o vencedor de cada rodada é retirado antes da seguinte.
    """
    variavel = re.search(r"\((\w+)\)", ORIGEM_AMBIENTE).group(1)
    ordem = []
    with tempfile.TemporaryDirectory() as pasta:
        banco = os.path.join(pasta, "banco.sqlite")
        for nome in ARQUIVOS_DE_SEGREDOS_DO_GATEWAY:
            with open(os.path.join(pasta, nome), "w", encoding="utf-8") as f:
                f.write(f"{variavel}=valor-falso-de-{nome}\n")

        with unittest.mock.patch.dict(os.environ, {variavel: "valor-falso-do-ambiente"}):
            assert chave_de_cifra(banco)[1] == ORIGEM_AMBIENTE, "o ambiente não venceu os arquivos"
        ordem.append(variavel)

        restantes = list(ARQUIVOS_DE_SEGREDOS_DO_GATEWAY)
        with unittest.mock.patch.dict(os.environ, {variavel: ""}):
            while restantes:
                origem = chave_de_cifra(banco)[1]
                vencedor = next(nome for nome in restantes if origem.startswith(nome + " ("))
                ordem.append(vencedor)
                restantes.remove(vencedor)
                os.remove(os.path.join(pasta, vencedor))
    return ordem


def lugar_citado(item: str, ordem: list):
    """Qual dos lugares da chave um item da lista numerada nomeia, se nomeia algum."""
    arquivos = [nome for nome in ordem[1:] if f"`{nome}`" in item]
    if arquivos:
        return arquivos[0]
    return ordem[0] if ordem[0] in item else None


class TestVariantesDocumentadas(unittest.TestCase):
    def test_the_page_exists_and_the_indexes_link_to_it(self):
        self.assertTrue(os.path.isfile(os.path.join(WIKI, PAGINA)), f"falta docs/wiki/{PAGINA}")
        for indice in ("_Sidebar.md", "Home.md"):
            self.assertIn(f"({PAGINA})", ler(indice), f"{indice} não liga {PAGINA}")

    def test_every_measured_variant_has_a_table_row_in_both_languages(self):
        for metade in metades():
            colunas = primeira_tabela(metade)
            for variante, marcador in VARIANTES.items():
                self.assertTrue(
                    any(marcador in celula for celula in colunas),
                    f"nenhuma linha da tabela de compatibilidade para a variante: {variante}",
                )

    def test_every_gateway_and_store_the_refusals_name_is_on_the_page(self):
        motivos = recusas_do_codigo()
        nomes = set()
        for padrao in NOMES_NAS_RECUSAS:
            achados = {nome for motivo in motivos for nome in re.findall(padrao, motivo)}
            self.assertTrue(achados, f"nenhuma recusa do código casa com: {padrao}")
            nomes |= achados
        self.assertIn(NOME_DO_GATEWAY, nomes, "a recusa por schema não nomeia o gateway esperado")
        for metade in metades():
            for nome in sorted(nomes):
                self.assertIn(nome, metade, f"a página não cita o que a recusa nomeia: {nome}")

    def test_the_messages_the_page_quotes_are_the_ones_the_code_gives(self):
        """Uma citação que não é mais a frase do código manda o leitor procurar o que não existe."""
        citadas = recusas_como_a_pagina_as_cita()
        self.assertEqual(len(citadas), 9)
        for metade in metades():
            for frase in citadas:
                self.assertIn(frase, metade, "a página não cita, letra por letra, o que o código diz")

    def test_the_encryption_key_places_are_listed_in_the_order_the_code_reads_them(self):
        ordem = ordem_da_chave_no_codigo()
        self.assertEqual(len(ordem), 3, f"o código lê a chave de {len(ordem)} lugares, não de três")
        for metade in metades():
            citados = [lugar_citado(item, ordem) for item in itens_numerados(metade)]
            self.assertEqual(
                [lugar for lugar in citados if lugar],
                ordem,
                "a lista numerada da chave de cifra não segue a ordem do código",
            )

    def test_the_key_guidance_names_every_file_and_the_page_quotes_it(self):
        """A recusa por chave cita os dois arquivos; a página dizia que ela cita sempre o `server.env`."""
        from omni_rtksync.cli import ORIENTACAO_DA_CHAVE

        # ".env" está dentro de "server.env": o nome mais longo sai antes de procurar o outro.
        resto = ORIENTACAO_DA_CHAVE
        for nome in sorted(ARQUIVOS_DE_SEGREDOS_DO_GATEWAY, key=len, reverse=True):
            self.assertIn(nome, resto, "a orientação não cita um arquivo de onde a chave é lida")
            resto = resto.replace(nome, "", 1)

        trecho = re.search(r"copie o valor de (.+?\));", ORIENTACAO_DA_CHAVE).group(1)
        for metade in metades():
            self.assertIn(f"(`{trecho}`)", metade, "a página não cita os arquivos como a mensagem os escreve")


if __name__ == "__main__":
    unittest.main()
