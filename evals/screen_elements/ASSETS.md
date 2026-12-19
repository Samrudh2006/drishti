# Offline benchmark asset provenance

No model, runtime, font, or language-pack weights are bundled with this branch. Licences for images are beside each corpus. Component links and hashes below identify exactly what was measured. All experiments ran offline after bringing in the files, with ONNX Runtime's CPU execution provider limited to one compute thread. No remote model code or native app actions run from an inference adapter.

| Reference | Provenance | Licence |
| --- | --- | --- |
| Shipped OCR | System Tesseract 4.1.1 and installed `eng.traineddata`, packaged on Ubuntu | Apache-2.0 |
| Extra Indic OCR packs | [Tesseract tessdata_fast](https://github.com/tesseract-OCR/tessdata_fast), tag `4.1.0`, `hin.traineddata` and `tel.traineddata` | Apache-2.0 |
| TinyCLIP | [ONNX model](https://huggingface.co/onnx-community/TinyCLIP-ViT-8M-16-Text-3M-YFCC15M-ONNX) pinned to `9463a9c508a344c837ffefe9d724f3827bf2dc79`; upstream [TinyCLIP weights](https://huggingface.co/wkcn/TinyCLIP-ViT-8M-16-Text-3M-YFCC15M) | MIT on both model cards |
| GoClick | [ThreeLucky/Goclick-Ondevice](https://huggingface.co/ThreeLucky/Goclick-Ondevice) at `f981a89da56bbed4c19ea6b6681622b1374108be`; preprocessing and output convention checked against the [Android adapter](https://github.com/Zhouzheyu-HUST/Goclick-Ondevice) | MIT model card; original offline Python adapter here under Drishti MIT |
| Experimental libraries | NumPy 2.5.5, ONNX Runtime 1.32.0, OpenCV Python headless 5.1.0.95, tokenizers 0.22.2, Pillow 13.0.0 (system GTK capture used Python with PyGObject) | Respective open-source distribution licences; not redistributed |

Place verified files in an asset directory outside the corpora. `tessdata/configs/tsv` must be copied from the system Tesseract installation; a directory containing only `*.traineddata` can silently produce plain text instead of TSV, which is not a valid OCR benchmark. The TinyCLIP Hugging Face release stores the model at `onnx/model_int8.onnx`; place it at `tinyclip/model_int8.onnx`.

```text
7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2  tessdata/eng.traineddata
4c73ffc59d497c186b19d1e90f5d721d678ea6b2e277b719bee4e2af12271825  tessdata/hin.traineddata
d10691fddd5b67802e1c12800ebb321d3b8bcd8d24a2ac3ff206f93188c04ab5  tessdata/tel.traineddata
844d1a46ab18acf50c989e541b12fe3b6dc7f8d6004725b4e992d142788e0600  tinyclip/model_int8.onnx
6d9109cc838977f3ca94a379eec36aecc7c807e1785cd729660ca2fc0171fb35  tinyclip/tokenizer.json
6aa8cdb3a33598c45e35b05b5b0e6dfa2d891e64800e88f2ebd00e725160f381  goclick/decoder_model_int8.onnx
cab406d70f578e70c821f5b2187cc712358b08512e496aea038724ad6f8eb449  goclick/encoder_model_int8.onnx
847bbeab6174d66a88898f729d52fa8d355fafe1bea101cf960dd404581df70e  goclick/tokenizer.json
7420aaf2ca55759a5a31239df9b9a5915c94e6e5a14eb8175bab408e24169d3b  goclick/vision_encoder_int8.onnx
```

Qwen3-VL 2B, already named in Drishti config, was not run on this one-core, approximately 2 GiB environment. The standard [Ollama release](https://ollama.com/library/qwen3-vl:2b-instruct) advertises a 1.9 GB quantized download before runtime overhead. No model comparison result should be attributed to it.
