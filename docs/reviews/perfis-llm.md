# Revisão dos perfis de servidores de chat

Revisão assistida por IA da [especificação](../specs/rapidas/perfis-llm.md).

## Escopo e bloqueadores

Nenhum bloqueador identificado. A tela de cadastro usa o adaptador de chat
existente. O domínio continua sem acesso ao cofre. Os dois contratos de
arquitetura passaram. Perfis antigos não precisam de migração.

## Verificação

- No piloto do Textual, cadastrar, cancelar, editar, selecionar, salvar e
  reabrir. A revisão detectou que reconstruir o seletor voltava ao primeiro
  provedor. O teste de reabertura cobre a correção.
- Comparar a URL, o modelo e a autorização do pedido de tradução depois
  de reler o TOML. Conferir que o arquivo não contém o endereço nem a chave.
- Simular HTTP 401, ausência da rota de modelos, resposta inválida, resultado
  atrasado e cofre indisponível. Trocar de provedor ou de família limpa a
  chave ainda não salva. Um modelo manual ausente da lista continua escolhido.
- Duas cópias passaram em lint, formatação, contratos de arquitetura e
  696 testes com 96% de cobertura. O mypy passou nos arquivos alterados.

## Limites

O teste de conexão só consulta o catálogo. Não mede qualidade, custo nem
permissão para inferência. Os testes usaram HTTP interceptado e cofre em
memória. Não foi exercitado o cofre nativo em cada sistema operacional.
Ao substituir o endereço ou a chave, a referência anterior pode continuar
no cofre. A remoção de entradas antigas não faz parte desta mudança.
