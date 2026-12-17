(function () {
  var data = window.TAPLINK;
  if (!data || !data.profile) {
    return;
  }

  var profile = data.profile;
  var links = (data.links || [])
    .filter(function (item) {
      return item && item.enabled !== false && item.href && item.label;
    })
    .sort(function (a, b) {
      return (a.order || 0) - (b.order || 0);
    });

  function stampFace(name, lines, kinds) {
    var face = document.createElement("span");
    face.className = "stamp-face " + name;
    lines.forEach(function (part, index) {
      var line = document.createElement("span");
      if (kinds[index]) {
        line.className = kinds[index];
      }
      line.textContent = part;
      face.appendChild(line);
    });
    return face;
  }

  function stampPhotoFace(src) {
    var face = document.createElement("span");
    face.className = "stamp-face stamp-back";
    var img = document.createElement("img");
    img.className = "stamp-photo";
    img.src = src;
    img.alt = "";
    face.appendChild(img);
    return face;
  }

  function setText(selector, value) {
    var node = document.querySelector(selector);
    if (node && value) {
      node.textContent = value;
    }
  }

  var name = document.querySelector("[data-name]");
  if (name && profile.name && profile.name.length) {
    name.replaceChildren();
    profile.name.forEach(function (part) {
      var line = document.createElement("span");
      line.textContent = part;
      name.appendChild(line);
    });
    document.title = profile.name.join(" ");
  }

  setText("[data-kicker]", profile.kicker);
  setText("[data-status]", profile.status);
  setText("[data-legend]", profile.legend);
  setText("[data-footer]", profile.footer);
  setText("[data-code]", profile.code);
  setText("[data-mark]", profile.mark);
  setText("[data-age]", profile.age);
  setText("[data-from]", profile.from);
  setText("[data-to]", profile.to);
  setText("[data-from-coord]", profile.fromCoord);
  setText("[data-to-coord]", profile.toCoord);
  setText("[data-from-verb]", profile.fromVerb);
  setText("[data-to-verb]", profile.toVerb);

  if (profile.from && profile.to) {
    setText("[data-route]", profile.from + " — " + profile.to);
  }

  var stamp = document.querySelector("[data-stamp]");
  if (stamp) {
    var frontLines = profile.stamp && profile.stamp.length ? profile.stamp : ["Хокаге", "первухи"];
    var backLines = profile.stampBack && profile.stampBack.length ? profile.stampBack : ["25", "в полную"];
    var spin = document.createElement("span");
    spin.className = "stamp-spin";
    spin.appendChild(stampFace("stamp-front", frontLines, []));
    if (profile.stampPhoto) {
      spin.appendChild(stampPhotoFace(profile.stampPhoto));
    } else {
      spin.appendChild(stampFace("stamp-back", backLines, ["stamp-count", "stamp-note"]));
    }
    stamp.replaceChildren(spin);
    stamp.classList.remove("is-turned");
    stamp.setAttribute("aria-pressed", "false");

    var closeTimer = 0;
    stamp.addEventListener("click", function () {
      window.clearTimeout(closeTimer);
      var open = stamp.classList.toggle("is-turned");
      stamp.setAttribute("aria-pressed", open ? "true" : "false");
      if (!open) {
        return;
      }
      closeTimer = window.setTimeout(function () {
        stamp.classList.remove("is-turned");
        stamp.setAttribute("aria-pressed", "false");
      }, 5000);
    });
  }

  var list = document.querySelector("[data-links]");
  if (!list) {
    return;
  }

  if (!links.length) {
    var empty = document.createElement("p");
    empty.className = "links-empty";
    empty.textContent = "Ссылок пока нет.";
    list.appendChild(empty);
  } else {
    var fragment = document.createDocumentFragment();
    links.forEach(function (item, index) {
      var row = document.createElement("a");
      row.className = "link";
      row.href = item.href;
      row.target = "_blank";
      row.rel = "noopener noreferrer";

      var num = document.createElement("span");
      num.className = "link-index";
      num.textContent = item.code || String(index + 1).padStart(2, "0");

      var body = document.createElement("span");
      body.className = "link-body";

      var label = document.createElement("span");
      label.className = "link-label";
      label.textContent = item.label;
      body.appendChild(label);

      if (item.meta) {
        var meta = document.createElement("span");
        meta.className = "link-meta";
        meta.textContent = item.meta;
        body.appendChild(meta);
      }

      if (item.description) {
        var desc = document.createElement("span");
        desc.className = "link-desc";
        desc.textContent = item.description;
        body.appendChild(desc);
      }

      var go = document.createElement("span");
      go.className = "link-go";
      go.setAttribute("aria-hidden", "true");
      go.textContent = "→";

      row.append(num, body, go);
      fragment.appendChild(row);
    });
    list.appendChild(fragment);
  }

  var clock = document.querySelector("[data-clock]");
  if (!clock) {
    return;
  }

  var format = new Intl.DateTimeFormat("ru-RU", {
    hour: "2-digit",
    minute: "2-digit",
    timeZone: "Europe/Moscow",
    hourCycle: "h23"
  });

  var renderClock = function () {
    clock.textContent = format.format(new Date());
  };

  renderClock();
  setInterval(renderClock, 10000);
})();
