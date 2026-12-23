document.addEventListener("DOMContentLoaded", () => {
  const uploadForm = document.getElementById("upload-form");
  const uploadStatus = document.getElementById("upload-status");
  const processButton = document.getElementById("process-button");
  const processStatus = document.getElementById("process-status");
  const results = document.getElementById("results");
  const clips = document.getElementById("clips");
  let videoId = null;

  function setStatus(element, message, kind = "") {
    element.textContent = message;
    element.className = `status ${kind}`.trim();
  }

  uploadForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const fileInput = document.getElementById("video-file");
    const formData = new FormData();
    formData.append("file", fileInput.files[0]);

    setStatus(uploadStatus, "Uploading...", "info");
    processButton.disabled = true;

    try {
      const response = await fetch("/api/videos", {
        method: "POST",
        body: formData,
      });
      const result = await response.json();
      if (!response.ok) {
        throw new Error(result.detail || "Upload failed");
      }

      videoId = result.video_id;
      setStatus(uploadStatus, `Uploaded ${result.filename}`, "success");
      processButton.disabled = false;
    } catch (error) {
      setStatus(
        uploadStatus,
        error instanceof Error ? error.message : "Upload failed",
        "error"
      );
    }
  });

  processButton.addEventListener("click", async () => {
    if (!videoId) {
      return;
    }

    setStatus(processStatus, "Transcribing and finding moments...", "info");
    processButton.disabled = true;
    results.classList.add("hidden");
    clips.replaceChildren();

    try {
      const response = await fetch(`/api/videos/${videoId}/process`, {
        method: "POST",
      });
      const result = await response.json();
      if (!response.ok) {
        throw new Error(result.detail || "Processing failed");
      }

      setStatus(
        processStatus,
        `Created ${result.moments.length} captioned clip(s).`,
        "success"
      );
      result.moments.forEach((moment, index) => {
        const card = document.createElement("article");
        card.className = "clip-card";

        const heading = document.createElement("h3");
        heading.textContent = `${index + 1}. ${moment.title}`;
        card.appendChild(heading);

        const reason = document.createElement("p");
        reason.textContent = moment.reason;
        card.appendChild(reason);

        const timing = document.createElement("p");
        timing.className = "timing";
        timing.textContent = `${moment.start.toFixed(1)}s to ${moment.end.toFixed(1)}s`;
        card.appendChild(timing);

        const video = document.createElement("video");
        video.controls = true;
        video.src = moment.clip_url;
        card.appendChild(video);

        const captions = document.createElement("details");
        const summary = document.createElement("summary");
        summary.textContent = "View generated captions";
        captions.appendChild(summary);
        const captionText = document.createElement("p");
        captionText.textContent = moment.captions.join(" ");
        captions.appendChild(captionText);
        card.appendChild(captions);

        clips.appendChild(card);
      });
      results.classList.remove("hidden");
    } catch (error) {
      setStatus(
        processStatus,
        error instanceof Error ? error.message : "Processing failed",
        "error"
      );
    } finally {
      processButton.disabled = false;
    }
  });
});
