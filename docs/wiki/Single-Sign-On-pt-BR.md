# Entrada federada: entrar por um provedor de identidade

[English](Single-Sign-On.md) | Português (Brasil)

O painel pode aceitar uma segunda porta: um provedor de identidade que você já opera — Google
Workspace, Microsoft Entra ID, Okta, Keycloak — por **OpenID Connect**. É opcional e nasce
desligada. O formulário local de usuário e senha fica, a menos que você desligue **Login local
(Usuário e senha)** nas Configurações.

> **Deixe o formulário local ligado.** Com **Login local** desligado e um provedor configurado, o
> formulário recusa qualquer senha, inclusive a credencial de recuperação. O HTTP Basic, a porta
> que scripts usam, passa a aceitar só a credencial de recuperação. Se o provedor
> de identidade estiver fora do ar nessa hora, a volta ao formulário é `SSO_DISABLED=1` no ambiente. Um painel cuja
> única porta é o servidor de outra pessoa é um painel que você perde no dia em que aquele
> servidor amanhece mal.

---

## Antes de começar

**O painel precisa de um endereço público estável.** A entrada federada funciona mandando o
navegador ao provedor e fazendo-o voltar a um endereço que você registrou lá antes. Se esse
endereço muda, toda tentativa de entrar termina com o provedor recusando a volta.

Isso descarta o túnel rápido da Cloudflare, que ganha um nome novo a cada subida — veja
[Remote Access](Remote-Access-pt-BR.md). Use uma destas opções:

- um túnel Cloudflare **nomeado**, com um nome que é seu;
- **Tailscale**, com o nome estável da máquina na sua tailnet;
- qualquer proxy reverso na frente do painel, com nome fixo.

O que você escolher vira o **endereço público do painel** no formulário, e é dele que o painel monta
o endereço de retorno — nunca do cabeçalho `Host` que o navegador manda, porque quem escolhe esse
cabeçalho é quem faz a requisição.

---

## Ligando

Entre com a senha local e clique em **Configurações**, no cabeçalho. A janela tem duas abas,
OpenID Connect e SAML 2.0.

| Campo | O que vai nele |
|---|---|
| Endereço público do painel | `https://painel.exemplo.com` — exato, sem barra no fim |
| Endereço de retorno | é exibido, não digitado. Copie para o provedor |
| Issuer | `https://accounts.google.com`, ou o que seu provedor publicar |
| ID do cliente | da aplicação que você registrar no provedor |
| Segredo do cliente | do mesmo lugar. Só de escrita: veja abaixo |
| Escopos | deixe `openid email profile` a menos que saiba por que não |
| Domínios autorizados | `exemplo.com,filial.exemplo.com` |
| E-mails autorizados | `chefe@exemplo.com` |
| Habilitar OpenID Connect (OIDC) | ligue por último, com o resto preenchido |
| Login local (Usuário e senha) | deixe ligado; veja a nota no topo |
| Sua senha atual do painel | obrigatória — veja abaixo |

Três desses campos se comportam de um jeito que vale conhecer.

**O segredo do cliente nunca volta.** O campo mostra pontinhos quando há um segredo guardado, e
fica vazio quando não há. Salvar com ele em branco MANTÉM o que já estava lá; só se escreve, nunca
se lê. Ele mora num arquivo de permissão `0600` ao lado da credencial de recuperação, e não no banco
de preferências. Você também pode defini-lo no ambiente, em `OIDC_CLIENT_SECRET`: aí o ambiente
vence e o campo fica travado — a mesma regra que `DASHBOARD_PASSWORD` já segue.

**A lista de autorizados é obrigatória e não pode ficar vazia.** "Entrar com o Google" sem filtro
significa que toda conta Google do planeta entra no seu painel. O painel recusa ligar o SSO com as
duas listas em branco, e recusa concluir uma entrada se de algum modo as encontrar vazias depois.

**Sua senha atual do painel é pedida de novo.** Você já está autenticado, então isso parece atrito à
toa. Não é: sem ela, uma sessão de oito horas roubada bastaria para apontar o painel a um provedor
hostil e pôr o atacante na lista de autorizados — acesso permanente, que sobrevive a você trocar a
senha.

---

## Configurando no Google Workspace

1. Abra o console do Google Cloud e escolha (ou crie) um projeto.
2. **APIs e serviços → Tela de consentimento OAuth.** Escolha **Interno** se o painel é só para
   gente do seu Workspace; só isso já impede que contas de fora cheguem à tela de consentimento.
   Preencha o nome do aplicativo e o e-mail de suporte.
3. **APIs e serviços → Credenciais → Criar credenciais → ID do cliente OAuth.**
   Tipo de aplicativo: **Aplicativo da Web**.
4. Em **URIs de redirecionamento autorizados**, cole o *Endereço de retorno* que o painel mostrou.
   Ele termina em `/sso/oidc/callback`. Tem de bater caractere por caractere, inclusive o `https` e
   a porta, se houver.
5. Salve. O Google exibe o ID e o segredo do cliente uma única vez — copie os dois para o painel
   agora.
6. No painel: issuer `https://accounts.google.com`, domínios autorizados = o domínio do seu
   Workspace, provedor ativo = OpenID Connect, digite a senha do painel, salve.
7. Saia e olhe a tela de entrada. Abaixo do formulário de senha há agora um botão
   **Entrar com accounts.google.com**.

Se o botão não aparecer, o painel não conseguiu ler o documento de descoberta do provedor. É
problema de rede, não de configuração — o painel esconde o botão de propósito, em vez de oferecer
uma porta que não abre.

## Entra ID e Okta

O formato é o mesmo; só os nomes mudam de lugar.

**Microsoft Entra ID** — registre uma aplicação em *Registros de aplicativo*, acrescente o endereço
de retorno como URI de redirecionamento do tipo **Web**, crie um segredo em *Certificados e
segredos*, e use o issuer que aparece no link do *documento de metadados do OpenID Connect* (algo
como `https://login.microsoftonline.com/<locatario>/v2.0`). Cole sem a parte
`/.well-known/openid-configuration`.

**Okta** — crie uma *OIDC / Web Application*, aponte a URI de redirecionamento de entrada para o
endereço de retorno, e use a URL da sua organização como issuer (`https://sua-org.okta.com`, ou a
URL do servidor de autorização personalizado, se usar um).

Nos dois casos, o issuer que você digita tem de ser **exatamente** o valor que o provedor declara
como `issuer` nos metadados dele. O painel compara os dois e recusa seguir se diferirem — é essa
conferência que impede a resposta de um provedor ser aceita como se fosse de outro.

---

## Quando o provedor cai

Em ordem de quão pouco você precisa fazer:

1. **Entre com a senha, simplesmente.** O formulário está ali enquanto **Login local** estiver
   ligado. É a resposta quase sempre, e é por isso que esse interruptor deve ficar ligado.
2. **A credencial de recuperação continua valendo.** `admin` mais a credencial de recuperação entra pelo
   mesmo formulário, logo também só com **Login local** ligado. Veja
   [Authentication](Authentication.md).
3. **Scripts e monitoramento não passam pelo provedor.** Tudo que não pede HTML — `curl`, cron,
   seu monitor de disponibilidade — autentica por Basic Auth: com a senha do painel, ou só com a
   credencial de recuperação enquanto o **Login local** estiver desligado.
4. **Desligue sem abrir o painel.** Defina `SSO_DISABLED=1` no ambiente e suba o serviço de novo.
   Isso vence o que estiver no banco, não toca em nada, e se desfaz removendo a variável. Use quando
   o provedor não estiver apenas lento, e sim errado — mandando gente para o lugar errado, ou
   recusando um domínio que antes aceitava.

Para desligar pela tela: Configurações → desligue **Habilitar OpenID Connect (OIDC)** e
**Habilitar SAML 2.0** → digite a senha do painel → salvar.

> **Uma coisa que não é defeito.** *Sair* apaga apenas a sessão do painel. Sua sessão no provedor de
> identidade continua aberta, então o clique seguinte no botão de SSO pode entrar direto, sem pedir
> nada. Logout federado não existe nesta versão.

---

## O que é conferido na volta

Quando o provedor devolve o navegador, o painel recusa na primeira coisa que não fecha, e toda
recusa produz **a mesma mensagem na tela**. Dizer se foi o estado ou a lista de autorizados também
diria ao atacante até onde ele chegou; o motivo real vai para o log.

| Conferido | Por que está na lista |
|---|---|
| Teto de tentativas por endereço | as rotas do acesso federado são públicas, então têm um teto próprio, do tamanho do do formulário; a página de outro site que embute uma delas recebe 403 |
| Cookie de estado presente e com assinatura íntegra | sem a assinatura, quem escreve os dois lados casa sempre |
| Estado da URL igual ao do cookie | é o que impede o CSRF de login — ser autenticado na conta do atacante |
| Estado ainda não usado | além do cookie, o servidor lembra o que consumiu: uso único de verdade |
| Sem erro, e com código presente | |
| Código trocado com prova de posse da chave | o código passa pela barra de endereços e fica no histórico; a chave nunca sai do cookie |
| `iss` igual ao issuer configurado | um provedor por vez, então há uma única resposta certa |
| `aud` contendo o ID do cliente | um token legítimo emitido para OUTRO serviço não pode valer aqui |
| Não vencido, e emitido há menos de cinco minutos | tolerância generosa transforma prazo em decoração |
| Nonce igual ao do cookie | amarra o token àquela ida específica |
| As informações do usuário e o token descrevem o mesmo sujeito | prova que a troca aconteceu de verdade |
| E-mail confirmado pelo provedor | senão um endereço não verificado basta para entrar |
| E-mail ou domínio na lista de autorizados | |

Só então a sessão é emitida — **o mesmo cookie assinado** que o formulário de senha emite, com a
mesma validade de oito horas e as mesmas propriedades. Não existe um segundo tipo de sessão. A lista é lida de novo a cada pedido: tirar a pessoa dela, ou desligar o acesso federado, encerra na hora a sessão que ela tinha aberta. A sessão é emitida para `sso:<e-mail>`, e um nome de usuário local nesse formato é recusado ao salvar as credenciais do painel.

A página de pouso é uma página de verdade com um redirecionamento dentro, e não um redirecionamento
HTTP: navegadores não carregam um cookie estrito de mesmo site por uma cadeia de redirecionamento
que começou em outro site, e você aterrissaria de volta no formulário com uma sessão perfeitamente
boa no bolso. O destino é sempre a raiz do painel — nenhum parâmetro da URL vira destino.

Cada uma dessas recusas tem um teste que a exercita com entrada ruim, em
`tests/test_sso_oidc.py`.

---

## SAML 2.0 no painel

O painel usa o extra `saml` do Python. Para ativá-lo no contêiner, execute na raiz:

```bash
docker build --build-arg ENABLE_SAML=1 -t omnirtksync:saml .
```

No serviço do sincronizador do Compose, use `image: omnirtksync:saml`. A imagem padrão mantém apenas a opção OIDC.

O [exemplo Keycloak em Docker](https://github.com/pathbit/9RTKSync/blob/main/examples/saml-keycloak/README.pt-BR.md) registra os três painéis de teste. Nesse exemplo, o descritor do realm está em `http://localhost:19557/realms/rtksync-lab/protocol/saml/descriptor`.

No Keycloak, crie um cliente SAML com o Entity ID do painel em `/sso/saml/metadata` e a URL de POST em `/sso/saml/acs`. Habilite a assinatura da resposta e da asserção, selecione NameID no formato e-mail e deixe a asserção sem criptografia. Desative **Client signature required** nesse cliente. O painel envia a AuthnRequest por HTTP-Redirect. Copie do descritor público do realm o Entity ID, a URL de SSO HTTP-Redirect e o certificado de assinatura. No painel, preencha esses campos, a URL base e a lista de e-mails ou domínios permitidos. O painel disponibiliza os metadados do SP a operadores autenticados.

---

## Onde cada coisa fica guardada

| O quê | Onde | Por que ali |
|---|---|---|
| Issuer, ID do cliente, endereço público, listas de autorizados | banco de preferências do painel, chaves com prefixo `sso.` | nada disso é segredo; é a mesma tabela do idioma |
| Segredo do cliente | arquivo de permissão `0600` no diretório de dados | segredo não mora em banco que a tela lê |
| Quais formas de entrada estão ligadas (OpenID Connect, SAML, login local) | preferências | são interruptores, não segredos |
| O estado da ida | cookie assinado de vida curta, mais uma lista de estados consumidos em memória | morre em dez minutos e sozinho não dá acesso a nada |

O diretório de dados é o mesmo que o resto do painel já usa — veja `DATA_DIR` em
[Configuration](Configuration.md).
