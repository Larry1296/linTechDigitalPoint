// Small pictures of a PDF's pages, so the right ones are chosen by looking. The older-browser build of pdf.js is used:
// a cyber's computers are not always up to date.
import { getDocument, GlobalWorkerOptions } from "pdfjs-dist/legacy/build/pdf.mjs";
import PdfWorker from "pdfjs-dist/legacy/build/pdf.worker.min.mjs?worker";

/** Opens the PDF for its pictures: { draw(page, canvas, width), close() }. */
export async function openPictures(file, password) {
  GlobalWorkerOptions.workerPort ||= new PdfWorker();
  const task = getDocument({ data: new Uint8Array(await file.arrayBuffer()), password, isEvalSupported: false });
  const pdf = await task.promise;
  return {
    draw: async (number, canvas, width) => {
      const page = await pdf.getPage(number);
      const viewport = page.getViewport({ scale: width / page.getViewport({ scale: 1 }).width });
      canvas.width = Math.round(viewport.width);
      canvas.height = Math.round(viewport.height);
      await page.render({ canvasContext: canvas.getContext("2d"), viewport }).promise;
      page.cleanup();
    },
    close: () => task.destroy(),
  };
}
