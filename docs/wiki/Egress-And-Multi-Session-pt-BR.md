# Várias sessões numa conta: de onde sai o tráfego

[English](Egress-And-Multi-Session.md) | Português (Brasil) | [Español](Egress-And-Multi-Session-es.md)

Provedores permitem que uma conta tenha várias sessões ao mesmo tempo. O que dá
problema não é a quantidade de sessões — é **como elas aparecem de fora**.
Quando um gateway distribui várias contas por uma única máquina, todas essas
contas mostram o mesmo endereço de origem, e é esse padrão que chama atenção.

Esta página documenta o que o gateway já oferece para controlar isso e o que
o sincronizador mostra a respeito. Cada detalhe de esquema abaixo foi lido das imagens
`decolua/9router` e `diegosouzapw/omniroute` em execução — cada seção nomeia o gateway que descreve.
Nada aqui é uma afirmação sobre a política de qualquer provedor, que não temos
como verificar e não repetimos.

---

## O que o OmniRoute já modela

Três tabelas, todas presentes no esquema que vem com ele:

| Tabela | O que guarda |
| --- | --- |
| `proxy_registry` | Os endpoints de saída: `host`, `port`, `username`, `password`, `region`, `country_code`, mais as medidas `latency_ms`, `quality_score`, `anonymity` e `google_access`. |
| `proxy_assignments` | O vínculo: `proxy_id`, `scope`, `scope_id`, `position`. Único por `(scope, scope_id, proxy_id)`. |
| `proxy_scope_rotation` | Por escopo: `strategy`, `cursor`, `sticky_window_minutes`, `rotated_at`. |

`scope` assume três valores no código: **`global`**, **`provider`** e
**`account`**. Há mais duas chaves na própria linha da conexão:
`provider_connections.proxy_enabled` e `per_key_proxy_enabled`.

### A propriedade que importa

O seletor corta caminho quando um escopo resolve para exatamente um proxy — com
uma única entrada, ela é devolvida direto, sem consultar rotação nenhuma.

Isso dá o arranjo que você quer sem nada a mais:

> **Um proxy atribuído em `scope='account'` para um dado id de conexão = aquela
> conta sempre sai por aquele endereço.**

Medido no OmniRoute 3.8.56, isso valeu para um provedor em endereço não privado,
e o pedido falhou quando o proxy estava fora do ar. Um provedor numa faixa privada
foi alcançado direto, com o proxy no ar ou parado. A medição está em
[Teste de saída de rede](Egress-Testing-pt-BR.md).

Quando há rotação envolvida, o `sticky_window_minutes` mantém a mesma escolha por
uma janela; o padrão gravado quando uma linha de escopo é criada é de **30 minutos**.
Rotação é o contrário do que você quer por conta: ela faz uma conta aparecer
de vários endereços ao longo do tempo.

### Como configurar

Pelas telas e pela API do próprio OmniRoute — o sincronizador nunca escreve aqui:

1. Cadastre cada saída na tela **Settings → Proxies** do próprio OmniRoute (`/api/settings/proxies` — a API do gateway, não a deste painel).
2. Vincule uma à conexão, escolhendo o escopo **account**, para que a atribuição
   fique com `scope='account'` e `scope_id` igual ao id da conexão.
3. Ligue `proxy_enabled` nessa conexão.
4. Deixe exatamente **um** proxy nesse escopo. Uma entrada só significa sem rotação.

Verificação, sem sair da máquina:

```sql
SELECT c.name,
       COALESCE(NULLIF(r.name,''), r.host || ':' || r.port) AS egress
FROM provider_connections c
LEFT JOIN proxy_assignments a ON a.scope = 'account' AND a.scope_id = c.id
LEFT JOIN proxy_registry    r ON r.id = a.proxy_id
ORDER BY c.name;
```

Toda linha com `egress` NULL divide o endereço do host com todas as outras linhas assim.

---

## O que o 9Router modela

O 9Router guarda os pools na tabela `proxyPools` e o vínculo **dentro da
conexão**, em `providerSpecificData`:

- `proxyPoolId` — por qual pool esta conexão sai;
- `connectionProxyEnabled` — o interruptor por conexão, que precisa ser `true`.

Mesmo princípio, armazenamento diferente: o vínculo pertence à conexão em vez
de ficar numa tabela de atribuição separada.

---

## O que o sincronizador mostra

O painel mostra o vínculo **somente para leitura**, por conexão:

- **saída própria** — a conta tem a própria saída, e o painel diz o nome dela;
- **divide o endereço do gateway com N contas** — não há vínculo. O aviso aparece a partir da
  segunda conta nessa situação; uma só mostra **endereço do gateway (única conta)**;
- **saída desconhecida** — o banco não traz informação de proxy para a conta.

O sincronizador nunca cria, edita nem apaga um proxy, uma atribuição ou uma
estratégia de rotação. Ele lê e diz o que achou. O roteamento continua sendo do
gateway, o único componente que consegue de fato aplicá-lo a um pedido.

---

## Tailscale: o que resolve e o que não resolve

O Tailscale é um jeito de *obter* endereços de saída; ele não substitui o vínculo
acima.

- Um **exit node** dá ao host do gateway um endereço de saída estável — o do nó.
  É útil quando você quer um endereço conhecido e estável em vez do que o seu
  provedor de internet entregar. Mas é **um endereço para o host inteiro**: com
  várias contas no mesmo gateway, todas continuam dividindo esse endereço. Um
  exit node sozinho não separa contas.
- **Vários exit nodes** separam, mas só se cada conta estiver vinculada a um
  diferente — e o vínculo é exatamente a atribuição `scope='account'` descrita
  acima. O Tailscale fornece os endereços; o OmniRoute decide qual conta usa
  qual.
- `--advertise-exit-node` mais `--exit-node` são ajustes por host. Para rotear
  por conta, você ainda precisa de um endpoint HTTP/SOCKS por nó, cadastrado em
  `proxy_registry` como qualquer outra saída.

Vale o mesmo para qualquer fornecedor de endereços — um VPS, um proxy
residencial, um segundo link. A parte que separa contas é o vínculo por conta,
não a tecnologia que produziu o endereço.

### Padrões razoáveis

- Uma saída por conta quando várias contas do mesmo provedor estão no mesmo
  gateway.
- Prefira **estabilidade a rotação** para uma conta nomeada: uma conta cujo
  endereço muda a cada poucos minutos parece menos uma pessoa, não mais.
- Mantenha a saída e a conta na mesma região quando o provedor for sensível à
  região; `proxy_registry.country_code` existe para isso.
- Confira `google_access` na linha do registro antes de vincular a ela uma
  conexão do Google — a coluna existe porque nem toda saída consegue alcançá-lo.
