# Perfis de servidores compatíveis com OpenAI

Pedido [#25](https://github.com/YuudaiNoboru/tradutor-ebook/issues/25). Quem alterna
entre um servidor local e outro hospedado deve poder cadastrar ambos pela tela
de configuração, testar a conexão e escolher um modelo antes de traduzir.

- Reusar o adaptador de chat e a descoberta existentes. Nenhum provedor novo
  por marca, nenhuma dependência nova e nenhuma mudança no padrão.
- Guardar URL e chave no cofre, com referências distintas por perfil. Ao mudar
  de endereço, exigir uma nova chave. Cancelar ou falhar no teste não grava nada.
- Conferir o cadastro com o piloto do Textual, reler o TOML e observar as
  requisições com transporte simulado. Validar também a troca de perfil
  com uma consulta pendente e o modo de tradução automática.
