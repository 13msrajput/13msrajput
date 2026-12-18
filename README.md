<h1 align="center">Mohit Singh Rajput</h1><p align="center">
  <strong>AI/ML Engineer &nbsp;·&nbsp; Applied GenAI &nbsp;·&nbsp; Agentic Systems &amp; RAG</strong>
</p><p align="center">
  <a href="https://linkedin.com/in/13msrajput"><img src="https://img.shields.io/badge/LinkedIn-0A66C2?style=for-the-badge" alt="LinkedIn" height="28"></a>
  <a href="https://github.com/13msrajput"><img src="https://img.shields.io/badge/GitHub-24292F?style=for-the-badge&amp;logo=github&amp;logoColor=FFFFFF" alt="GitHub" height="28"></a>
  <a href="https://www.kaggle.com/13msrajput"><img src="https://img.shields.io/badge/Kaggle-00678A?style=for-the-badge&amp;logo=kaggle&amp;logoColor=FFFFFF" alt="Kaggle" height="28"></a>
  <a href="https://leetcode.com/u/13msrajput"><img src="https://img.shields.io/badge/LeetCode-343941?style=for-the-badge&amp;logo=leetcode&amp;logoColor=FFC355" alt="LeetCode" height="28"></a>
  <a href="mailto:mohitsinghrajput1307@gmail.com"><img src="https://img.shields.io/badge/Email-AC3633?style=for-the-badge&amp;logo=gmail&amp;logoColor=FFFFFF" alt="Email" height="28"></a>
</p>I build machine learning systems for incident investigation and computer vision. I’m currently working on retrieval-augmented generation (RAG) and testing whether the evidence an agent cites supports its answers.
Selected work
SentinelAI · Incident investigation
A checkout timeout can start with a database running out of connections. I built SentinelAI to trace failures across 11 simulated services using Isolation Forest and a dependency graph. Its incident reports cite metrics, traces, and relevant runbook passages.

In a held-out simulation benchmark, the dependency graph ranked the faulty service first in 30 of 30 cases, compared with 14 of 30 for the highest anomaly score alone.
Facial expression recognition · Computer vision
I trained a CNN from scratch and fine-tuned MobileNetV2 on FER-2013, then benchmarked three TensorFlow Lite exports for each model.

For MobileNetV2, mean inference time over 100 runs fell from 79.16 ms in Keras to 4.15 ms in TensorFlow Lite (FP32). Both reached 58.35% accuracy on the same 2,000 test images. INT8 quantization reduced latency to 1.61 ms and accuracy to 56.35%.
Technical stack
<table>
  <tr>
    <td><strong>Machine learning</strong></td>
    <td>
      <a href="https://scikit-learn.org/stable/"><img src="https://img.shields.io/badge/scikit--learn-253549?style=flat&amp;logo=scikitlearn&amp;logoColor=FFB85C" alt="scikit-learn" height="23"></a>
      <a href="https://xgboost.readthedocs.io/en/stable/"><img src="https://img.shields.io/badge/XGBoost-253549?style=flat" alt="XGBoost" height="23"></a>
      <a href="https://lightgbm.readthedocs.io/en/stable/"><img src="https://img.shields.io/badge/LightGBM-253549?style=flat" alt="LightGBM" height="23"></a>
      <a href="https://catboost.ai/docs/en/"><img src="https://img.shields.io/badge/CatBoost-253549?style=flat" alt="CatBoost" height="23"></a>
    </td>
  </tr>
  <tr>
    <td><strong>Deep learning &amp; vision</strong></td>
    <td>
      <a href="https://docs.pytorch.org/docs/stable/"><img src="https://img.shields.io/badge/PyTorch-253549?style=flat&amp;logo=pytorch&amp;logoColor=FF735F" alt="PyTorch" height="23"></a>
      <a href="https://www.tensorflow.org/"><img src="https://img.shields.io/badge/TensorFlow-253549?style=flat&amp;logo=tensorflow&amp;logoColor=FFAB43" alt="TensorFlow" height="23"></a>
      <a href="https://keras.io/"><img src="https://img.shields.io/badge/Keras-253549?style=flat&amp;logo=keras&amp;logoColor=FF656B" alt="Keras" height="23"></a>
      <a href="https://docs.opencv.org/4.x/"><img src="https://img.shields.io/badge/OpenCV-253549?style=flat&amp;logo=opencv&amp;logoColor=AD9DFF" alt="OpenCV" height="23"></a>
      <a href="https://onnx.ai/"><img src="https://img.shields.io/badge/ONNX-253549?style=flat&amp;logo=onnx&amp;logoColor=F0F6FC" alt="ONNX" height="23"></a>
      <a href="https://ai.google.dev/edge/litert"><img src="https://img.shields.io/badge/LiteRT%20%28TFLite%29-253549?style=flat&amp;logo=tensorflow&amp;logoColor=FFAB43" alt="LiteRT (TFLite)" height="23"></a>
    </td>
  </tr>
  <tr>
    <td><strong>LLMs &amp; agents</strong></td>
    <td>
      <a href="https://docs.langchain.com/oss/python/langgraph/overview"><img src="https://img.shields.io/badge/LangGraph-253549?style=flat&amp;logo=langgraph&amp;logoColor=68E3CD" alt="LangGraph" height="23"></a>
      <a href="https://docs.langchain.com/oss/python/langchain/overview"><img src="https://img.shields.io/badge/LangChain-253549?style=flat&amp;logo=langchain&amp;logoColor=68E3CD" alt="LangChain" height="23"></a>
      <a href="https://platform.openai.com/docs/overview"><img src="https://img.shields.io/badge/OpenAI-253549?style=flat" alt="OpenAI" height="23"></a>
      <a href="https://platform.claude.com/docs/en/intro"><img src="https://img.shields.io/badge/Claude-253549?style=flat&amp;logo=claude&amp;logoColor=FFAC83" alt="Claude" height="23"></a>
      <a href="https://console.groq.com/docs/overview"><img src="https://img.shields.io/badge/Groq-253549?style=flat" alt="Groq" height="23"></a>
      <a href="https://docs.ollama.com/"><img src="https://img.shields.io/badge/Ollama-253549?style=flat&amp;logo=ollama&amp;logoColor=F0F6FC" alt="Ollama" height="23"></a>
      <a href="https://qwen.readthedocs.io/en/latest/"><img src="https://img.shields.io/badge/Qwen-253549?style=flat&amp;logo=qwen&amp;logoColor=B8A4FF" alt="Qwen" height="23"></a>
    </td>
  </tr>
  <tr>
    <td><strong>NLP &amp; retrieval</strong></td>
    <td>
      <a href="https://huggingface.co/docs"><img src="https://img.shields.io/badge/Hugging%20Face-253549?style=flat&amp;logo=huggingface&amp;logoColor=FFD21E" alt="Hugging Face" height="23"></a>
      <a href="https://huggingface.co/docs/transformers/"><img src="https://img.shields.io/badge/Transformers-253549?style=flat&amp;logo=huggingface&amp;logoColor=FFD21E" alt="Transformers" height="23"></a>
      <a href="https://www.nltk.org/"><img src="https://img.shields.io/badge/NLTK-253549?style=flat" alt="NLTK" height="23"></a>
      <a href="https://docs.trychroma.com/"><img src="https://img.shields.io/badge/ChromaDB-253549?style=flat" alt="ChromaDB" height="23"></a>
      <a href="https://scikit-learn.org/stable/modules/generated/sklearn.feature_extraction.text.TfidfVectorizer.html"><img src="https://img.shields.io/badge/TF--IDF-253549?style=flat&amp;logo=scikitlearn&amp;logoColor=FFB85C" alt="TF-IDF" height="23"></a>
    </td>
  </tr>
  <tr>
    <td><strong>Data tools</strong></td>
    <td>
      <a href="https://numpy.org/doc/stable/"><img src="https://img.shields.io/badge/NumPy-253549?style=flat&amp;logo=numpy&amp;logoColor=66CCFF" alt="NumPy" height="23"></a>
      <a href="https://pandas.pydata.org/docs/"><img src="https://img.shields.io/badge/pandas-253549?style=flat&amp;logo=pandas&amp;logoColor=C6ABFF" alt="pandas" height="23"></a>
      <a href="https://matplotlib.org/stable/"><img src="https://img.shields.io/badge/Matplotlib-253549?style=flat" alt="Matplotlib" height="23"></a>
      <a href="https://seaborn.pydata.org/"><img src="https://img.shields.io/badge/Seaborn-253549?style=flat" alt="Seaborn" height="23"></a>
      <a href="https://docs.pydantic.dev/latest/"><img src="https://img.shields.io/badge/Pydantic-253549?style=flat&amp;logo=pydantic&amp;logoColor=FF88BA" alt="Pydantic" height="23"></a>
    </td>
  </tr>
  <tr>
    <td><strong>Languages</strong></td>
    <td>
      <a href="https://docs.python.org/3/"><img src="https://img.shields.io/badge/Python-253549?style=flat&amp;logo=python&amp;logoColor=FFD451" alt="Python" height="23"></a>
      <a href="https://doc.rust-lang.org/"><img src="https://img.shields.io/badge/Rust-253549?style=flat&amp;logo=rust&amp;logoColor=FFB28B" alt="Rust" height="23"></a>
      <a href="https://www.open-std.org/jtc1/sc22/wg21/"><img src="https://img.shields.io/badge/C%2B%2B-253549?style=flat&amp;logo=cplusplus&amp;logoColor=76B7FF" alt="C++" height="23"></a>
      <a href="https://www.open-std.org/jtc1/sc22/wg14/"><img src="https://img.shields.io/badge/C-253549?style=flat&amp;logo=c&amp;logoColor=BCD2E8" alt="C" height="23"></a>
      <a href="https://dev.java/learn/"><img src="https://img.shields.io/badge/Java-253549?style=flat&amp;logo=openjdk&amp;logoColor=FFB370" alt="Java" height="23"></a>
      <a href="https://www.typescriptlang.org/docs/"><img src="https://img.shields.io/badge/TypeScript-253549?style=flat&amp;logo=typescript&amp;logoColor=72B7FF" alt="TypeScript" height="23"></a>
      <a href="https://developer.mozilla.org/en-US/docs/Web/JavaScript"><img src="https://img.shields.io/badge/JavaScript-253549?style=flat&amp;logo=javascript&amp;logoColor=F7DF1E" alt="JavaScript" height="23"></a>
    </td>
  </tr>
  <tr>
    <td><strong>Web &amp; APIs</strong></td>
    <td>
      <a href="https://react.dev/learn"><img src="https://img.shields.io/badge/React-253549?style=flat&amp;logo=react&amp;logoColor=61DAFB" alt="React" height="23"></a>
      <a href="https://nodejs.org/api/"><img src="https://img.shields.io/badge/Node.js-253549?style=flat&amp;logo=nodedotjs&amp;logoColor=9BDD7D" alt="Node.js" height="23"></a>
      <a href="https://fastapi.tiangolo.com/"><img src="https://img.shields.io/badge/FastAPI-253549?style=flat&amp;logo=fastapi&amp;logoColor=52E2CA" alt="FastAPI" height="23"></a>
      <a href="https://flask.palletsprojects.com/en/stable/"><img src="https://img.shields.io/badge/Flask-253549?style=flat&amp;logo=flask&amp;logoColor=E4EDF7" alt="Flask" height="23"></a>
      <a href="https://docs.streamlit.io/"><img src="https://img.shields.io/badge/Streamlit-253549?style=flat&amp;logo=streamlit&amp;logoColor=FF7375" alt="Streamlit" height="23"></a>
      <a href="https://html.spec.whatwg.org/"><img src="https://img.shields.io/badge/HTML5-253549?style=flat&amp;logo=html5&amp;logoColor=FF8B66" alt="HTML5" height="23"></a>
      <a href="https://www.w3.org/Style/CSS/"><img src="https://img.shields.io/badge/CSS-253549?style=flat&amp;logo=css&amp;logoColor=BB9DFF" alt="CSS" height="23"></a>
    </td>
  </tr>
  <tr>
    <td><strong>Databases &amp; SQL</strong></td>
    <td>
      <a href="https://www.postgresql.org/docs/current/sql.html"><img src="https://img.shields.io/badge/SQL-253549?style=flat" alt="SQL" height="23"></a>
      <a href="https://www.postgresql.org/docs/"><img src="https://img.shields.io/badge/PostgreSQL-253549?style=flat&amp;logo=postgresql&amp;logoColor=8DC4F9" alt="PostgreSQL" height="23"></a>
      <a href="https://www.sqlite.org/docs.html"><img src="https://img.shields.io/badge/SQLite-253549?style=flat&amp;logo=sqlite&amp;logoColor=84D1FC" alt="SQLite" height="23"></a>
      <a href="https://docs.sqlalchemy.org/"><img src="https://img.shields.io/badge/SQLAlchemy-253549?style=flat&amp;logo=sqlalchemy&amp;logoColor=FF7C83" alt="SQLAlchemy" height="23"></a>
      <a href="https://supabase.com/docs"><img src="https://img.shields.io/badge/Supabase-253549?style=flat&amp;logo=supabase&amp;logoColor=45DBA1" alt="Supabase" height="23"></a>
    </td>
  </tr>
  <tr>
    <td><strong>MLOps &amp; testing</strong></td>
    <td>
      <a href="https://docs.docker.com/"><img src="https://img.shields.io/badge/Docker-253549?style=flat&amp;logo=docker&amp;logoColor=57B7FF" alt="Docker" height="23"></a>
      <a href="https://docs.github.com/en/actions"><img src="https://img.shields.io/badge/GitHub%20Actions-253549?style=flat&amp;logo=githubactions&amp;logoColor=84BDFE" alt="GitHub Actions" height="23"></a>
      <a href="https://docs.pytest.org/en/stable/"><img src="https://img.shields.io/badge/pytest-253549?style=flat&amp;logo=pytest&amp;logoColor=86CFFB" alt="pytest" height="23"></a>
      <a href="https://playwright.dev/docs/intro"><img src="https://img.shields.io/badge/Playwright-253549?style=flat" alt="Playwright" height="23"></a>
      <a href="https://git-scm.com/docs"><img src="https://img.shields.io/badge/Git-253549?style=flat&amp;logo=git&amp;logoColor=FF835E" alt="Git" height="23"></a>
    </td>
  </tr>
  <tr>
    <td><strong>Cloud</strong></td>
    <td>
      <a href="https://docs.aws.amazon.com/"><img src="https://img.shields.io/badge/AWS-253549?style=flat" alt="AWS" height="23"></a>
      <a href="https://learn.microsoft.com/en-us/azure/"><img src="https://img.shields.io/badge/Azure-253549?style=flat" alt="Azure" height="23"></a>
      <a href="https://developers.cloudflare.com/"><img src="https://img.shields.io/badge/Cloudflare-253549?style=flat&amp;logo=cloudflare&amp;logoColor=FFB055" alt="Cloudflare" height="23"></a>
    </td>
  </tr>
</table>How I work
- Reproducibility. I version data splits, model settings, and evaluation scripts so others can rerun my experiments.
- Error analysis. I compare models with simple baselines and inspect per-class errors, especially for underrepresented classes.
- Reliability. I benchmark on the target hardware and test how the application responds when a model is unavailable.
Collaboration
I’m open to working on open-source ML tools, RAG evaluation, and efficient CPU inference. Email me or connect on LinkedIn.
