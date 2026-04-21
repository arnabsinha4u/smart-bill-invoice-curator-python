(function () {
  function formatCurrency(value) {
    const number = Number(value) || 0;
    return `EUR ${number.toFixed(2).replace(".", ",")}`;
  }

  function formatQuantity(value) {
    const number = Number(value) || 0;
    return Number.isInteger(number) ? String(number) : number.toFixed(3).replace(/\.?0+$/, "");
  }

  function recalcReview(root) {
    const form = root.querySelector("[data-review-form]");
    if (!form) {
      return;
    }

    let totalNet = 0;
    let totalGross = 0;
    form.querySelectorAll("[data-line-item]").forEach((lineItem) => {
      const quantity = Number(lineItem.querySelector("[data-line-item-quantity]")?.value || 0) || 1;
      const unitNet = Number(lineItem.querySelector("[data-line-item-unit-net]")?.value || 0) || 0;
      const taxRate = Number(lineItem.querySelector("[data-line-item-tax]")?.value || 0) || 0;
      const net = Number((quantity * unitNet).toFixed(2));
      const gross = Number((net * (1 + taxRate / 100)).toFixed(2));
      totalNet += net;
      totalGross += gross;
      const unitGross = quantity > 0 ? gross / quantity : 0;
      const title = lineItem.querySelector("[data-line-item-summary-title]");
      const netSummary = lineItem.querySelector("[data-line-item-summary-net]");
      const grossSummary = lineItem.querySelector("[data-line-item-summary-gross]");
      if (title) {
        title.textContent = `${formatQuantity(quantity)} × ${formatCurrency(unitNet)} net`;
      }
      if (netSummary) {
        netSummary.textContent = `Line net ${formatCurrency(net)} • Unit gross ${formatCurrency(unitGross)}`;
      }
      if (grossSummary) {
        grossSummary.textContent = `Line gross ${formatCurrency(gross)}`;
      }
    });

    const totalTax = Number((totalGross - totalNet).toFixed(2));
    const totalNetNode = form.parentElement?.querySelector("[data-total-net]");
    const totalTaxNode = form.parentElement?.querySelector("[data-total-tax]");
    const totalGrossNode = form.parentElement?.querySelector("[data-total-gross]");
    if (totalNetNode) totalNetNode.textContent = formatCurrency(totalNet);
    if (totalTaxNode) totalTaxNode.textContent = formatCurrency(totalTax);
    if (totalGrossNode) totalGrossNode.textContent = formatCurrency(totalGross);
  }

  function addReviewLineItem(root) {
    const trigger = root.querySelector("[data-add-line-item]");
    const template = root.querySelector("#line-item-template");
    const container = root.querySelector("[data-line-items-container]");
    if (!trigger || !template || !container || trigger.dataset.bound === "true") {
      return;
    }
    trigger.dataset.bound = "true";
    trigger.addEventListener("click", function () {
      const fragment = template.content.cloneNode(true);
      const idInput = fragment.querySelector('input[name="line_item_id"]');
      if (idInput) {
        idInput.value = typeof crypto !== "undefined" && crypto.randomUUID ? crypto.randomUUID() : `line-${Date.now()}`;
      }
      container.appendChild(fragment);
      recalcReview(root);
    });
  }

  function initReview(root) {
    if (!root.querySelector("[data-review-form]")) {
      return;
    }
    root.addEventListener("input", function (event) {
      if (event.target.closest("[data-review-form]")) {
        recalcReview(root);
      }
    });
    addReviewLineItem(root);
    recalcReview(root);
  }

  async function openCamera(root) {
    const panel = root.querySelector("[data-camera-panel]");
    const video = root.querySelector("[data-camera-video]");
    const loading = root.querySelector("[data-camera-loading]");
    const errorTarget = root.querySelector("[data-scan-error]");
    if (!panel || !video || !loading) {
      return;
    }
    if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) {
      if (errorTarget) {
        errorTarget.innerHTML = '<p class="soft-note soft-note--danger" role="status" aria-live="polite">Desktop camera access requires HTTPS or localhost. Use Browse files if this environment is not secure.</p>';
      }
      return;
    }
    panel.hidden = false;
    loading.hidden = false;
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" }, audio: false });
      root.__scanStream = stream;
      video.srcObject = stream;
      await video.play();
    } catch (_error) {
      if (errorTarget) {
        errorTarget.innerHTML = '<p class="soft-note soft-note--danger" role="status" aria-live="polite">Camera access was blocked or no desktop camera was found. Use Browse files if needed.</p>';
      }
      panel.hidden = true;
    } finally {
      loading.hidden = true;
    }
  }

  function closeCamera(root) {
    const panel = root.querySelector("[data-camera-panel]");
    const video = root.querySelector("[data-camera-video]");
    if (root.__scanStream) {
      root.__scanStream.getTracks().forEach((track) => track.stop());
      root.__scanStream = null;
    }
    if (video) {
      video.srcObject = null;
    }
    if (panel) {
      panel.hidden = true;
    }
  }

  async function capturePhoto(root) {
    const video = root.querySelector("[data-camera-video]");
    const input = root.querySelector("[data-upload-input]");
    if (!video || !input || !video.videoWidth || !video.videoHeight) {
      return;
    }
    const canvas = document.createElement("canvas");
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    const context = canvas.getContext("2d");
    if (!context) {
      return;
    }
    context.drawImage(video, 0, 0, canvas.width, canvas.height);
    const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.92));
    if (!blob) {
      return;
    }
    const file = new File([blob], `billcurator-camera-${Date.now()}.jpg`, { type: "image/jpeg" });
    const transfer = new DataTransfer();
    transfer.items.add(file);
    input.files = transfer.files;
    input.dispatchEvent(new Event("change", { bubbles: true }));
    closeCamera(root);
  }

  function initScan(root) {
    const input = root.querySelector("[data-upload-input]");
    const preview = root.querySelector("[data-scan-preview]");
    const placeholder = root.querySelector("[data-scan-preview-placeholder]");
    const openButton = root.querySelector("[data-open-camera]");
    const closeButton = root.querySelector("[data-close-camera]");
    const captureButton = root.querySelector("[data-capture-camera]");

    if (input && !input.dataset.bound) {
      input.dataset.bound = "true";
      input.addEventListener("change", function () {
        const file = input.files && input.files[0];
        if (!file) {
          return;
        }
        if (file.type.startsWith("image/")) {
          const reader = new FileReader();
          reader.onload = function () {
            if (preview) {
              preview.src = String(reader.result);
              preview.hidden = false;
            }
            if (placeholder) {
              placeholder.hidden = true;
            }
          };
          reader.readAsDataURL(file);
        } else if (placeholder) {
          placeholder.hidden = false;
          placeholder.textContent = "PDF selected. Preview is unavailable, but extraction will continue on submit.";
          if (preview) {
            preview.hidden = true;
          }
        }
      });
    }

    if (openButton && !openButton.dataset.bound) {
      openButton.dataset.bound = "true";
      openButton.addEventListener("click", function () {
        void openCamera(root);
      });
    }
    if (closeButton && !closeButton.dataset.bound) {
      closeButton.dataset.bound = "true";
      closeButton.addEventListener("click", function () {
        closeCamera(root);
      });
    }
    if (captureButton && !captureButton.dataset.bound) {
      captureButton.dataset.bound = "true";
      captureButton.addEventListener("click", function () {
        void capturePhoto(root);
      });
    }
  }

  function initialize(root) {
    initScan(root);
    initReview(root);
  }

  document.addEventListener("DOMContentLoaded", function () {
    initialize(document);
  });

  document.body.addEventListener("htmx:afterSwap", function (event) {
    initialize(event.target);
  });
})();

