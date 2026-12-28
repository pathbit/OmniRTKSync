# Entrada federada: entrar por um provedor de identidade

[English](Single-Sign-On.md) | Português (Brasil) | [Español](Single-Sign-On-es.md)

**Provedores OIDC privados.** Por padrão, o painel se conecta diretamente a endereços HTTPS públicos. Para um provedor interno, defina `OIDC_PRIVATE_ORIGINS` no ambiente do serviço com as origens exatas separadas por vírgulas (por exemplo, `https://idp.interno:8443`). Inclua o protocolo e a porta explícita, sem o caminho. Reinicie o serviço antes do teste. HTTP só é aceito em origens de loopback listadas explicitamente.

O painel pode aceitar uma segunda forma de entrar: um provedor de identidade que você já usa —
Google Workspace, Microsoft Entra ID, Okta, Keycloak — por **OpenID Connect**, ou SAML 2.0 numa
imagem construída com ele. É opcional e vem desligada. O formulário local de usuário e senha continua, a menos que você desligue o
**Login local (Usuário e senha)** em Configurações.

> **Deixe o formulário local ligado.** Com o **Login local** desligado e um provedor configurado, o
> formulário recusa qualquer senha, inclusive a credencial de recuperação. O HTTP Basic, a porta
> usada pelos scripts, passa então a aceitar só a credencial de recuperação. Se o provedor de
> identidade ficar fora de alcance, o caminho de volta ao formulário é `SSO_DISABLED=1` no
> ambiente. Um painel cuja única porta é o servidor de outra pessoa é um painel que você perde
> quando esse servidor tem uma manhã ruim.

---

## O que esta página cobre

| Seção | O que você encontra |
|---|---|
| [Antes de começar](#antes-de-começar) | o único pré-requisito que quebra tudo se você pular |
| [Como ligar](#como-ligar) | a tela, campo por campo |
| [Google Workspace](#configurando-no-google-workspace) | um provedor de verdade, do começo ao fim |
| [Entra ID e Okta](#entra-id-e-okta) | o que muda nos outros dois |
| [Quando o provedor cai](#quando-o-provedor-cai) | quatro caminhos de volta, em ordem de esforço |
| [O que é conferido na volta](#o-que-é-conferido-na-volta) | a lista, e por que cada item está nela |
| [SAML 2.0](#saml-20) | build opcional do contêiner e configuração do Keycloak |

---

## Antes de começar

**O painel precisa de um endereço público estável.** A entrada federada funciona mandando o
navegador ao provedor e fazendo-o voltar a um endereço que você cadastrou lá antes. Se esse endereço
mudar, toda tentativa de entrada termina com o provedor se recusando a voltar.

Isso descarta o quick tunnel da Cloudflare, que ganha um nome de host novo a cada subida — veja
[Acesso remoto](Remote-Access-pt-BR.md). Use um destes:

- um túnel **nomeado** da Cloudflare, com um nome de host seu;
- o **Tailscale**, usando o nome estável da máquina na sua tailnet;
- qualquer proxy reverso na frente do painel com um nome fixo.

O que você escolher vira o **endereço público do painel** no formulário, e o painel monta o
endereço de retorno a partir dele — nunca do cabeçalho `Host` que o navegador envia, porque esse
cabeçalho é escolhido por quem faz o pedido.

---

## Como ligar

Entre com a sua senha local e clique em **Configurações** na barra do cabeçalho. A janela tem duas
abas, OpenID Connect e SAML 2.0.

| Campo | O que vai nele |
|---|---|
| Endereço público do painel | `https://panel.example.com` — exato, sem barra no fim |
| Endereço de retorno a cadastrar no provedor | é mostrado, não digitado. Copie para o provedor |
| Emissor (issuer) | `https://accounts.google.com`, ou o que o seu provedor publicar |
| Identificador do cliente | da aplicação que você registra no provedor |
| Segredo do cliente | do mesmo lugar. Só escrita: veja abaixo |
| Escopos | deixe `openid email profile`, a menos que você saiba por que não |
| Domínios autorizados | `example.com,branch.example.com` |
| E-mails autorizados | `boss@example.com` |
| Habilitar OpenID Connect (OIDC) | ligue por último, depois que o resto estiver preenchido |
| Login local (Usuário e senha) | deixe ligado; veja a nota no topo |
| Sua senha atual do painel | obrigatória — veja abaixo |

Três deles se comportam de um jeito que vale conhecer.

**O segredo do cliente nunca volta.** O campo mostra pontos quando há um segredo guardado e fica em
branco quando não há. Salvar com ele em branco mantém o que já está lá; você só escreve, nunca lê.
Ele fica num arquivo com modo `0600` ao lado da credencial de recuperação, não no banco de
preferências. Você também pode defini-lo no ambiente como `OIDC_CLIENT_SECRET`, e então o ambiente
vence e o campo fica travado — a mesma regra que `DASHBOARD_PASSWORD` já segue.

**A lista de autorizados é obrigatória e não pode ficar vazia.** "Entrar com o Google" sem filtro
significa que toda conta Google do planeta entra no seu painel. O painel se recusa a ligar o SSO com
as duas listas em branco, e se recusa a concluir uma entrada se de algum jeito as encontrar em
branco depois.

**A sua senha atual do painel é pedida de novo.** Você já entrou, então isso parece atrito à toa.
Não é: sem isso, uma sessão de oito horas roubada bastaria para apontar o painel para um provedor
hostil e acrescentar o atacante à lista de autorizados — um acesso permanente que sobrevive à sua
troca de senha.

---

## Configurando no Google Workspace

1. Abra o console do Google Cloud e escolha (ou crie) um projeto.
2. **APIs & Services → OAuth consent screen.** Escolha **Internal** se o painel for só para pessoas
   do seu Workspace; só isso já impede que contas de fora cheguem à tela de consentimento.
   Preencha o nome do app e o e-mail de suporte.
3. **APIs & Services → Credentials → Create credentials → OAuth client ID.**
   Tipo de aplicação: **Web application**.
4. Em **Authorized redirect URIs**, cole o *Endereço de retorno a cadastrar no provedor* mostrado
   pelo painel. Ele termina em
   `/sso/oidc/callback`. Tem de bater caractere a caractere, inclusive o `https` e a porta, se
   houver.
5. Salve. O Google mostra o client ID e o client secret uma vez — copie os dois para o painel agora.
6. No painel: emissor `https://accounts.google.com`, domínios autorizados = o domínio do seu
   Workspace, **Habilitar OpenID Connect (OIDC)** ligado, digite a senha do painel e salve.
7. Saia e olhe a tela de entrada. Abaixo do formulário de senha agora há um botão
   **Entrar com accounts.google.com**.

Se o botão não aparecer, o painel não conseguiu alcançar o documento de descoberta do provedor. É um
problema de rede, não de configuração — o painel esconde o botão de propósito em vez de oferecer uma
porta que não abre.

## Entra ID e Okta

O formato é o mesmo; só os nomes mudam.

**Microsoft Entra ID** — registre uma aplicação em *App registrations*, acrescente o endereço de
retorno como URI de redirecionamento **Web**, crie um segredo em *Certificates & secrets* e use o
emissor do link *OpenID Connect metadata document* (ele tem a forma
`https://login.microsoftonline.com/<tenant>/v2.0`). Cole sem a parte
`/.well-known/openid-configuration`.

**Okta** — crie uma *OIDC / Web Application*, defina o sign-in redirect URI com o endereço de
retorno e use a URL da sua organização como emissor (`https://your-org.okta.com`, ou a URL do
servidor de autorização personalizado, se você usa um).

Nos dois, o emissor que você digita precisa ser **exatamente** o valor que o provedor informa como
`issuer` nos próprios metadados. O painel compara os dois e se recusa a seguir se forem diferentes —
é essa conferência que impede que a resposta de um provedor seja aceita como se viesse de outro.

---

## Quando o provedor cai

Em ordem de quão pouco você precisa fazer:

1. **Simplesmente entre com a sua senha.** O formulário está lá enquanto o **Login local** estiver
   ligado. É a resposta quase sempre, e é por isso que essa chave deve ficar ligada.
2. **A credencial de recuperação continua funcionando.** `admin` mais a credencial de recuperação
   entra pelo mesmo formulário, então também só enquanto o **Login local** estiver ligado. Veja [Autenticação](Authentication-pt-BR.md).
3. **Scripts e monitoramento nunca passam pelo provedor.** Tudo o que não pede HTML — `curl`, cron,
   a sua checagem de disponibilidade — se autentica com Basic Auth: com a senha do painel, ou só com
   a credencial de recuperação enquanto o **Login local** está desligado.
4. **Desligue sem abrir o painel.** Defina `SSO_DISABLED=1` no ambiente e suba o serviço de novo.
   Ele vence o que estiver no banco, não toca em nada e se desfaz removendo a variável. Use quando o
   provedor não estiver apenas lento, mas errado — mandando as pessoas para o lugar errado, ou
   recusando um domínio que antes aceitava.

Para desligar pela tela, em vez disso: Configurações → desligue **Habilitar OpenID Connect (OIDC)** e
**Habilitar SAML 2.0** → digite a senha do painel → salve.

> **Uma coisa que não é bug.** *Sair* encerra somente a sessão do painel. A sua sessão no provedor
> de identidade continua aberta, então o próximo clique no botão de SSO pode entrar direto sem pedir
> nada. A saída federada não está implementada nesta versão.

---

## O que é conferido na volta

Quando o provedor manda o navegador de volta, o painel recusa na primeira coisa que não fecha, e
toda recusa produz **a mesma mensagem na tela**. Dizer se foi o state ou a lista de autorizados
também contaria a um atacante até onde ele chegou; o motivo real vai para o log.

| Conferido | Por que está na lista |
|---|---|
| Teto de tentativas por endereço | as rotas de entrada federada são públicas, então têm um teto próprio, do tamanho do teto do formulário; uma página de outro site que embute uma delas recebe 403 |
| Cookie de estado assinado | o identificador aleatório vincula o navegador à entrada pendente |
| State da URL igual ao valor no servidor | evita CSRF de login |
| Identificador de uso único | o servidor consome a entrada pendente no primeiro retorno |
| Nenhum erro, e há um código | |
| Troca do código com PKCE | o painel envia o verificador diretamente ao endpoint de tokens do provedor |
| `iss` igual ao emissor configurado | há um só emissor OpenID Connect configurado, então há uma resposta certa |
| `aud` contém o client ID | um token válido emitido para *outro* serviço não pode funcionar aqui |
| Não expirado, e emitido há no máximo cinco minutos | uma tolerância generosa transforma prazo em enfeite |
| Nonce igual ao valor no servidor | vincula o token a essa entrada |
| As informações do usuário e o token descrevem a mesma pessoa | prova que a troca de fato aconteceu |
| E-mail confirmado pelo provedor | senão um endereço não verificado bastaria para entrar |
| E-mail ou domínio na lista de autorizados | |

Só então uma sessão é emitida — **o mesmo cookie assinado** que o formulário de senha emite, com a
mesma vida de oito horas e as mesmas propriedades. Não existe um segundo tipo de sessão. A lista de autorizados é lida de novo a cada pedido: tirar uma pessoa dela, ou desligar a entrada federada, encerra na hora a sessão que essa pessoa tinha aberta. A sessão é emitida para `sso:<e-mail>`, e um nome de usuário local nesse formato é recusado quando as credenciais do painel são salvas.

A página de chegada é uma página de verdade com um redirecionamento dentro, e não um
redirecionamento HTTP: os navegadores não levam um cookie same-site estrito por uma cadeia de
redirecionamentos que começou em outro site, e você cairia de volta no formulário de entrada com uma
sessão perfeitamente boa na mão. O destino é sempre a raiz do painel — nenhum parâmetro da URL é
usado como destino.

Cada uma dessas recusas tem um teste que a exercita com entrada ruim, em
`tests/test_sso_oidc.py`.

---

## SAML 2.0

O painel usa o extra `saml` do Python. Construa o contêiner com o extra a partir da raiz do repositório.

```bash
docker build --build-arg ENABLE_SAML=1 -t omnirtksync:saml .
```

Defina `image: omnirtksync:saml` no serviço do sincronizador no Compose. A imagem padrão oferece OIDC.

O [exemplo de Keycloak em Docker](https://github.com/pathbit/9RTKSync/blob/main/examples/saml-keycloak/README.pt-BR.md) registra os três painéis de teste. Nesse exemplo, o descritor do realm fica em `http://localhost:19557/realms/rtksync-lab/protocol/saml/descriptor`.

No Keycloak, crie um cliente SAML com o Entity ID do painel em `/sso/saml/metadata` e o endpoint de POST em `/sso/saml/acs`. Habilite a assinatura tanto da resposta quanto da asserção, use um NameID no formato e-mail e deixe a asserção sem criptografia. Desative **Client signature required** nesse cliente. O painel envia a AuthnRequest por HTTP-Redirect. Copie do descritor do realm o Entity ID do IdP, a URL de SSO por HTTP-Redirect e o certificado de assinatura. Informe-os no painel junto com a URL base e a lista de e-mails ou domínios autorizados. Operadores autenticados podem baixar os metadados do SP.

---

## Onde tudo fica guardado

| O quê | Onde | Por que ali |
|---|---|---|
| Emissor, client ID, endereço público, listas de autorizados | o banco de preferências do painel, chaves com o prefixo `sso.` | nada disso é segredo; é a mesma tabela do ajuste de idioma |
| Segredo do cliente | um arquivo com modo `0600` no diretório de dados | segredo não pertence a um banco que a tela lê |
| Quais formas de entrada estão ligadas (OpenID Connect, SAML, login local) | preferências | são chaves liga/desliga, não segredos |
| Entrada OIDC pendente | o servidor guarda o state, o nonce e o verificador PKCE em memória | expira após dez minutos ou no primeiro retorno |

O diretório de dados é o mesmo que o resto do painel já usa — veja `DATA_DIR` em
[Configuração](Configuration-pt-BR.md).
