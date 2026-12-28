# Várias sessões numa conta: de onde sai o tráfego

[English](Egress-And-Multi-Session.md) | Português (Brasil)

Provedores aceitam mais de uma sessão ativa por conta. O que costuma dar
problema não é a quantidade de sessões, e sim **como elas aparecem de fora**:
quando um gateway distribui várias contas por uma única máquina, todas saem pelo
mesmo endereço, e é esse padrão que chama atenção.

Esta página documenta o que o gateway **já oferece** para controlar isso e o que
o sincronizador mostra a respeito. Cada detalhe de schema foi lido das imagens `decolua/9router` e
`diegosouzapw/omniroute` em execução — cada seção diz de qual gateway trata.
Não há aqui nenhuma afirmação sobre política de fornecedor, que não temos como
verificar.

## O que o OmniRoute já modela

- `proxy_registry` — os endereços de saída (host, porta, usuário, senha, região,
  `country_code`, `google_access`, latência e pontuação de qualidade).
- `proxy_assignments` — o vínculo: `proxy_id`, `scope`, `scope_id`, `position`.
- `proxy_scope_rotation` — por escopo: `strategy`, `cursor`,
  `sticky_window_minutes`, `rotated_at`.

Os escopos no código são **`global`**, **`provider`** e **`account`**. Na própria
linha da conexão existem ainda `proxy_enabled` e `per_key_proxy_enabled`.

**A propriedade que importa:** quando um escopo resolve para exatamente um
proxy, o seletor devolve esse proxy direto, sem consultar rotação. Ou seja:

> **Um proxy vinculado em `scope='account'` para o id de uma conexão = aquela
> conta sai sempre pelo mesmo endereço.**

Medido no OmniRoute 3.8.56, isso valeu para um provedor em endereço não privado,
e o pedido falhou com o proxy parado. Um provedor em faixa privada foi alcançado
direto, com o proxy no ar ou parado. A medição está em
[Saída de rede](Egress-Testing-pt-BR.md).

Onde há rotação, `sticky_window_minutes` mantém a escolha por uma janela — o
padrão gravado ao criar a linha do escopo é de **30 minutos**. Rotação é o
oposto do que se quer por conta: faz uma conta aparecer de vários endereços.

**Como configurar** (pelas telas e pela API do próprio OmniRoute; o
sincronizador não escreve nada disso):

1. Cadastre cada saída em **Settings → Proxies**.
2. Vincule uma à conexão escolhendo o escopo **account**.
3. Ligue `proxy_enabled` naquela conexão.
4. Deixe **um único** proxy nesse escopo — um só significa sem rotação.

## O que o 9Router modela

Os pools ficam em `proxyPools` e o vínculo vive **dentro da conexão**, em
`providerSpecificData`: `proxyPoolId` diz por qual pool ela sai, e
`connectionProxyEnabled` precisa estar `true`. Mesmo princípio, armazenamento
diferente.

## O que o painel mostra

Somente leitura, por conexão: **vinculada** (com o nome da saída),
**compartilhada** (sai junto com as outras) ou **desconhecida** (instalação
anterior às tabelas de proxy). O sincronizador nunca cria, edita nem apaga
proxy, vínculo ou estratégia — quem manda no roteamento é o gateway, o único que
consegue de fato aplicá-lo a uma requisição.

## Tailscale: o que resolve e o que não resolve

- Um **exit node** dá ao host do gateway um endereço de saída estável — o do
  nó. É útil para ter um endereço conhecido em vez do que o provedor de internet
  entregar. Mas é **um endereço para o host inteiro**: com várias contas no
  mesmo gateway, todas continuam compartilhando. Exit node sozinho não separa
  contas.
- **Vários exit nodes** separam, desde que cada conta esteja vinculada a um
  deles — e o vínculo é exatamente o `scope='account'` acima. O Tailscale
  fornece os endereços; o OmniRoute decide qual conta usa qual.
- Para rotear por conta você ainda precisa de um endpoint HTTP/SOCKS por nó,
  cadastrado em `proxy_registry` como qualquer outra saída.

Vale o mesmo para qualquer origem de endereços — um VPS, um proxy residencial,
um segundo link. O que separa contas é o vínculo por conta, não a tecnologia que
produziu o endereço.

**Padrões razoáveis:** uma saída por conta quando várias contas do mesmo
provedor dividem um gateway; preferir **estabilidade a rotação** para conta
nomeada; manter saída e conta na mesma região quando o provedor for sensível a
isso; e conferir `google_access` antes de vincular uma conexão do Google.
