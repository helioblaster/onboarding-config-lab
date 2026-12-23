# Onboarding Config Lab

Projeto de estudo independente, com base preparada pelo Dot (IA). Dados e regras são completamente fictícios; não há integração com empresas, clientes, sistemas reais ou dados pessoais. O objetivo é praticar parametrização, importação, validação de bases e comunicação técnica no onboarding. Quem estudar o código deve conseguir explicar e modificar os testes e as regras.

## Execução

Python 3.10+; somente biblioteca padrão. Não requer credenciais, rede ou serviços.

```bash
python onboarding.py --input data/configs.csv --db onboarding.sqlite --output out
python -m unittest discover -s tests -v
```

A amostra tem nove linhas de dados: três configurações aceitas e seis ocorrências no relatório, incluindo duplicata, conflito e parâmetros inválidos. A segunda execução com o mesmo arquivo retorna `replay: true` e não cria registros adicionais. Por padrão nenhuma configuração existente é alterada: uma mudança vira ocorrência para revisão, não uma sobrescrita silenciosa.

## Arquitetura e saídas

- CSV com cabeçalho fixo; normalização de código, plano, canal e booleano. Fuso precisa pertencer a uma lista permitida.
- Regras: todos os campos são obrigatórios; códigos LAB-000; plano básico não usa portal; conflitos dentro do lote são separados; duplicatas idênticas contam uma vez.
- SQLite com chaves, transação, auditoria por SHA-256 de bytes do lote e consultas parametrizadas; importações concorrentes são serializadas.
- `summary.json`: contagem conciliada e identidade do lote.
- `support_issues.csv`: linha, código fictício, erro e encaminhamento sugerido.
- `active_settings.csv`: instantâneo de configurações aceitas em todos os lotes (campo enabled representa 0/1). Não significa que o atendimento foi ativado em um sistema real.

Nenhuma alteração de configuração existente é aplicada sem revisão. As regras não representam um produto comercial. O hash permite distinguir arquivos, não comprova origem ou autenticidade. Arquivos de saída e SQLite são locais; o estudo não trata autorização multi-tenant, criptografia em repouso ou retenção de dados. Não use dados de clientes reais.

## Exercícios para o estudante

1. Adicionar regra de dependência entre parâmetros, explicar casos de teste e revisar os resultados.
2. Implementar modo dry-run e testar que nenhuma tabela foi alterada.
3. Implementar relatório por plano e por motivo da ocorrência, usando SQL e comparando o total com o JSON.
4. Criar procedimento de alteração versionada com aprovação fictícia, mantendo histórico em vez de sobrescrever. Testar transação e conflitos.
5. Escrever uma mensagem de suporte explicando o conflito LAB-004, sem divulgar informações indevidas. Acrescentar um cenário de teste de regressão.

## Pontos de entrevista

Explique como diferencia duplicata idêntica de conflito e por que não usa UPSERT automático; como o hash de lote e a chave account_code atuam em níveis diferentes; por que parametriza SQL; e como uma falha de parsing afeta o banco.

Material de aprendizado assistido por IA; não equivale a experiência profissional nem comprova habilidade do estudante até que ele execute, entenda e estenda o projeto.
